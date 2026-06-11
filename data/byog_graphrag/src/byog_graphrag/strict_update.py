from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from datetime import datetime
from time import perf_counter
from collections.abc import Callable, Iterator
from typing import Any

import pandas as pd
import asyncio
import graphrag.api as api
from graphrag.callbacks.console_workflow_callbacks import ConsoleWorkflowCallbacks
from graphrag.config.embeddings import (
    community_full_content_embedding,
    entity_description_embedding,
    text_unit_text_embedding,
)
from graphrag.config.load_config import load_config
from graphrag.data_model.row_transformers import transform_entity_row_for_embedding
from graphrag_llm.embedding.embedding_factory import create_embedding
from graphrag_vectors.vector_store import VectorStoreDocument
from graphrag_vectors.vector_store_factory import create_vector_store

from byog_graphrag.config import load_project_settings
from byog_graphrag.entity_mapper import build_entity_lookup, build_entity_rows
from byog_graphrag.exporter import (
    ENTITY_COLUMNS,
    RELATIONSHIP_COLUMNS,
    TEXT_UNIT_COLUMNS,
    finalize_export_frames,
    write_export_tables,
)
from byog_graphrag.neo4j_reader import read_graph_evidence_for_employee_ids
from byog_graphrag.relationship_mapper import build_relationship_rows
from byog_graphrag.strict_state import (
    StrictStatePaths,
    read_anchor_membership,
    read_row_ownership,
    write_anchor_membership,
    write_applied_delta,
    write_row_ownership,
)
from byog_graphrag.text_unit_mapper import build_text_units

BASE_EMBEDDING_BATCH_SIZE = 64


def collect_affected_anchor_keys(
    *,
    previous_snapshot: dict[str, Any],
    current_snapshot: dict[str, Any],
    changed_employee_ids: list[str],
    deleted_employee_ids: list[str],
) -> set[tuple[str, str]]:
    """Collect potentially affected shared anchors from both old and new snapshots."""
    employee_ids = sorted(set(changed_employee_ids) | set(deleted_employee_ids))
    anchors: set[tuple[str, str]] = set()

    for snapshot in (previous_snapshot, current_snapshot):
        employees = snapshot.get("employees", {})
        for employee_id in employee_ids:
            payload = employees.get(employee_id, {}).get("profile_payload", {})
            org_name = payload.get("org_name")
            if org_name:
                anchors.add(("organization", f"organization:{org_name}"))

            department_name = payload.get("current_department_name")
            if org_name and department_name:
                anchors.add(
                    ("department", f"department:{org_name}::{department_name}")
                )

            position_name = payload.get("current_position_name")
            if org_name and position_name:
                anchors.add(("position", f"position:{org_name}::{position_name}"))

            org_unit_path = payload.get("current_org_path")
            if org_unit_path:
                anchors.add(("org_unit", f"org_unit:{org_unit_path}"))

            for education in payload.get("educations", []):
                school_name = education.get("毕业学校")
                if school_name:
                    anchors.add(("school", f"school:{school_name}"))

            for project in payload.get("projects", []):
                project_name = project.get("项目名称") or project.get("名称")
                if project_name:
                    anchors.add(("project", f"project:{project_name}"))

    return anchors


def compute_closure_employee_ids(
    *,
    changed_employee_ids: list[str],
    deleted_employee_ids: list[str],
    affected_anchor_keys: set[tuple[str, str]],
    anchor_membership: pd.DataFrame,
) -> list[str]:
    """Expand the strict update scope from changed employees to anchor-linked employees."""
    closure = set(changed_employee_ids) | set(deleted_employee_ids)
    if anchor_membership.empty or not affected_anchor_keys:
        return sorted(closure)

    affected_anchor_values = {anchor_key for _, anchor_key in affected_anchor_keys}
    matching_rows = anchor_membership[
        anchor_membership["anchor_key"].isin(affected_anchor_values)
    ]
    for employee_ids in matching_rows["employee_ids"].tolist():
        closure.update(employee_ids)
    return sorted(closure)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_table_or_empty(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    return pd.read_parquet(path)


def _merge_frames(current_df: pd.DataFrame, replacement_df: pd.DataFrame) -> pd.DataFrame:
    """Merge two frames while avoiding concat warnings for empty inputs."""
    if current_df.empty:
        return replacement_df.reset_index(drop=True).copy()
    if replacement_df.empty:
        return current_df.reset_index(drop=True).copy()
    return pd.concat([current_df, replacement_df], ignore_index=True, copy=False)


def _resolve_log_path(root: Path) -> Path:
    return root.resolve() / "logs" / "strict-update.log"


def _write_log(log_path: Path, message: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _log_stage_start(log_path: Path, label: str) -> float:
    _write_log(log_path, f"START {label}")
    return perf_counter()


def _log_stage_end(log_path: Path, label: str, started_at: float, extra: str | None = None) -> None:
    elapsed = perf_counter() - started_at
    suffix = f" | {extra}" if extra else ""
    _write_log(log_path, f"DONE  {label} | {elapsed:.2f}s{suffix}")


def _anchor_owner_key(row_id: str) -> str | None:
    if row_id.startswith("org:"):
        return f"organization:{row_id.removeprefix('org:')}"
    if row_id.startswith("dept:"):
        return f"department:{row_id.removeprefix('dept:')}"
    if row_id.startswith("pos:"):
        return f"position:{row_id.removeprefix('pos:')}"
    if row_id.startswith("school:"):
        return f"school:{row_id.removeprefix('school:')}"
    if row_id.startswith("project:"):
        return f"project:{row_id.removeprefix('project:')}"
    return None


def _anchor_entity_id(anchor_kind: str, anchor_key: str) -> str:
    raw_value = anchor_key.split(":", 1)[1]
    if anchor_kind == "organization":
        return f"org:{raw_value}"
    if anchor_kind == "department":
        return f"dept:{raw_value}"
    if anchor_kind == "position":
        return f"pos:{raw_value}"
    if anchor_kind == "school":
        return f"school:{raw_value}"
    if anchor_kind == "project":
        return f"project:{raw_value}"
    return anchor_key


def _build_row_ownership(
    entities_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    text_units_df: pd.DataFrame,
) -> pd.DataFrame:
    rows: list[dict[str, str]] = []

    for row in entities_df.to_dict(orient="records"):
        row_id = row["id"]
        if row_id.startswith("emp:"):
            rows.append(
                {
                    "table_name": "entities",
                    "row_id": row_id,
                    "owner_kind": "employee",
                    "owner_key": row_id.removeprefix("emp:"),
                }
            )
            continue
        anchor_key = _anchor_owner_key(row_id)
        if anchor_key:
            rows.append(
                {
                    "table_name": "entities",
                    "row_id": row_id,
                    "owner_kind": "anchor",
                    "owner_key": anchor_key,
                }
            )

    for row in relationships_df.to_dict(orient="records"):
        parts = str(row["id"]).split(":")
        if len(parts) >= 3:
            rows.append(
                {
                    "table_name": "relationships",
                    "row_id": row["id"],
                    "owner_kind": "employee",
                    "owner_key": parts[2],
                }
            )

    for row in text_units_df.to_dict(orient="records"):
        document_parts = str(row["document_id"]).split(":")
        if len(document_parts) >= 3:
            rows.append(
                {
                    "table_name": "text_units",
                    "row_id": row["id"],
                    "owner_kind": "employee",
                    "owner_key": document_parts[2],
                }
            )

    return pd.DataFrame(
        rows,
        columns=["table_name", "row_id", "owner_kind", "owner_key"],
    )


def _build_anchor_membership(current_snapshot: dict[str, Any]) -> pd.DataFrame:
    memberships: dict[tuple[str, str], set[str]] = {}
    employees = current_snapshot.get("employees", {})
    for employee_id, entry in employees.items():
        payload = entry.get("profile_payload", {})
        org_name = payload.get("org_name")
        if org_name:
            memberships.setdefault(
                ("organization", f"organization:{org_name}"), set()
            ).add(employee_id)

        department_name = payload.get("current_department_name")
        if org_name and department_name:
            memberships.setdefault(
                ("department", f"department:{org_name}::{department_name}"), set()
            ).add(employee_id)

        position_name = payload.get("current_position_name")
        if org_name and position_name:
            memberships.setdefault(
                ("position", f"position:{org_name}::{position_name}"), set()
            ).add(employee_id)

        org_unit_path = payload.get("current_org_path")
        if org_unit_path:
            memberships.setdefault(("org_unit", f"org_unit:{org_unit_path}"), set()).add(
                employee_id
            )

        for education in payload.get("educations", []):
            school_name = education.get("毕业学校")
            if school_name:
                memberships.setdefault(("school", f"school:{school_name}"), set()).add(
                    employee_id
                )

        for project in payload.get("projects", []):
            project_name = project.get("项目名称") or project.get("名称")
            if project_name:
                memberships.setdefault(
                    ("project", f"project:{project_name}"), set()
                ).add(employee_id)

    rows = [
        {
            "anchor_kind": anchor_kind,
            "anchor_key": anchor_key,
            "employee_ids": sorted(employee_ids),
            "entity_id": _anchor_entity_id(anchor_kind, anchor_key),
        }
        for (anchor_kind, anchor_key), employee_ids in sorted(memberships.items())
    ]
    return pd.DataFrame(
        rows,
        columns=["anchor_kind", "anchor_key", "employee_ids", "entity_id"],
    )


def compute_changed_row_ids(
    old_df: pd.DataFrame,
    new_df: pd.DataFrame,
    *,
    compare_columns: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """Return deleted, updated, and inserted row ids based on stable row ids."""
    if "id" in old_df.columns:
        old_df = old_df.drop_duplicates(subset=["id"], keep="last").reset_index(
            drop=True
        )
    if "id" in new_df.columns:
        new_df = new_df.drop_duplicates(subset=["id"], keep="last").reset_index(
            drop=True
        )
    old_by_id = old_df.set_index("id", drop=False).to_dict(orient="index")
    new_by_id = new_df.set_index("id", drop=False).to_dict(orient="index")
    deleted_ids = sorted(set(old_by_id) - set(new_by_id))
    inserted_ids = sorted(set(new_by_id) - set(old_by_id))
    updated_ids = sorted(
        row_id
        for row_id in set(old_by_id) & set(new_by_id)
        if any(
            old_by_id[row_id].get(column) != new_by_id[row_id].get(column)
            for column in compare_columns
        )
    )
    return deleted_ids, updated_ids, inserted_ids


def _ensure_vector_store_ready(vector_store) -> None:
    if not hasattr(vector_store, "document_collection"):
        vector_store.create_index()


def _report_progress(
    progress_callback: Callable[[str], None] | None, message: str
) -> None:
    if progress_callback is not None:
        progress_callback(message)


def _iter_frame_batches(
    frame: pd.DataFrame, batch_size: int
) -> Iterator[tuple[int, int, pd.DataFrame]]:
    for start in range(0, len(frame), batch_size):
        end = min(start + batch_size, len(frame))
        yield start, end, frame.iloc[start:end]


def _is_full_vector_rebuild(
    *,
    old_frame: pd.DataFrame,
    new_frame: pd.DataFrame,
    deleted_ids: list[str],
    updated_ids: list[str],
    inserted_ids: list[str],
) -> bool:
    return (
        len(old_frame) == 0
        and len(new_frame) > 0
        and not deleted_ids
        and not updated_ids
        and len(inserted_ids) == len(new_frame)
    )


def _build_vector_documents(
    batch_rows: pd.DataFrame,
    embeddings: list[Any],
) -> list[VectorStoreDocument]:
    documents: list[VectorStoreDocument] = []
    for (_, row), response in zip(batch_rows.iterrows(), embeddings, strict=False):
        if isinstance(response, Exception):
            raise response
        documents.append(
            VectorStoreDocument(
                id=row["id"],
                vector=response.first_embedding,
                data={},
            )
        )
    return documents


def sync_base_embeddings(
    root: Path,
    *,
    old_entities: pd.DataFrame,
    new_entities: pd.DataFrame,
    old_text_units: pd.DataFrame,
    new_text_units: pd.DataFrame,
    progress_callback: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Synchronize text-unit and entity embeddings explicitly by stable ids."""
    text_deleted, text_updated, text_inserted = compute_changed_row_ids(
        old_text_units,
        new_text_units,
        compare_columns=["text"],
    )
    entity_deleted, entity_updated, entity_inserted = compute_changed_row_ids(
        old_entities,
        new_entities,
        compare_columns=["title", "description"],
    )

    stats = {
        "text_deleted": len(text_deleted),
        "text_updated": len(text_updated),
        "text_inserted": len(text_inserted),
        "entity_deleted": len(entity_deleted),
        "entity_updated": len(entity_updated),
        "entity_inserted": len(entity_inserted),
    }

    _report_progress(
        progress_callback,
        (
            "sync base embeddings changes "
            f"text(+{stats['text_inserted']}/~{stats['text_updated']}/-{stats['text_deleted']}) "
            f"entity(+{stats['entity_inserted']}/~{stats['entity_updated']}/-{stats['entity_deleted']})"
        ),
    )

    if not any(stats.values()):
        return stats

    config = load_config(root_dir=root)
    model_config = config.get_embedding_model_config(config.embed_text.embedding_model_id)
    model = create_embedding(model_config)

    text_full_rebuild = _is_full_vector_rebuild(
        old_frame=old_text_units,
        new_frame=new_text_units,
        deleted_ids=text_deleted,
        updated_ids=text_updated,
        inserted_ids=text_inserted,
    )
    entity_full_rebuild = _is_full_vector_rebuild(
        old_frame=old_entities,
        new_frame=new_entities,
        deleted_ids=entity_deleted,
        updated_ids=entity_updated,
        inserted_ids=entity_inserted,
    )

    text_store = None
    if text_deleted or text_updated or text_inserted:
        text_store = create_vector_store(
            config.vector_store,
            config.vector_store.index_schema[text_unit_text_embedding],
        )
        text_store.connect()
        if text_full_rebuild:
            _report_progress(
                progress_callback,
                "sync base embeddings text vector mode=full_rebuild",
            )
            text_store.create_index()
        else:
            _report_progress(
                progress_callback,
                "sync base embeddings text vector mode=incremental",
            )
            _ensure_vector_store_ready(text_store)

    entity_store = None
    if entity_deleted or entity_updated or entity_inserted:
        entity_store = create_vector_store(
            config.vector_store,
            config.vector_store.index_schema[entity_description_embedding],
        )
        entity_store.connect()
        if entity_full_rebuild:
            _report_progress(
                progress_callback,
                "sync base embeddings entity vector mode=full_rebuild",
            )
            entity_store.create_index()
        else:
            _report_progress(
                progress_callback,
                "sync base embeddings entity vector mode=incremental",
            )
            _ensure_vector_store_ready(entity_store)

    if text_deleted and text_store is not None:
        text_store.remove(text_deleted)
    if entity_deleted and entity_store is not None:
        entity_store.remove(entity_deleted)

    text_rows = new_text_units[new_text_units["id"].isin(text_updated + text_inserted)]
    if not text_rows.empty:
        text_total = len(text_rows)
        _report_progress(
            progress_callback,
            (
                "sync base embeddings text embeddings start "
                f"rows={text_total} batch_size={BASE_EMBEDDING_BATCH_SIZE}"
            ),
        )
        for start, end, batch_rows in _iter_frame_batches(
            text_rows, BASE_EMBEDDING_BATCH_SIZE
        ):
            _report_progress(
                progress_callback,
                f"sync base embeddings text embeddings batch rows={start + 1}-{end}/{text_total}",
            )
            embedding_started_at = perf_counter()
            text_embeddings = model.embedding_batch(
                [{"input": [row["text"]]} for _, row in batch_rows.iterrows()],
                concurrency=4,
            )
            embedding_seconds = perf_counter() - embedding_started_at

            documents = _build_vector_documents(batch_rows, text_embeddings)
            vector_write_started_at = perf_counter()
            if not text_full_rebuild:
                updated_batch_ids = [
                    str(document.id)
                    for document in documents
                    if document.id in text_updated
                ]
                if updated_batch_ids:
                    text_store.remove(updated_batch_ids)
            text_store.load_documents(documents)
            vector_write_seconds = perf_counter() - vector_write_started_at

            _report_progress(
                progress_callback,
                (
                    "sync base embeddings text embeddings batch timing "
                    f"rows={start + 1}-{end}/{text_total} "
                    f"embedding_seconds={embedding_seconds:.2f} "
                    f"vector_write_seconds={vector_write_seconds:.2f}"
                ),
            )
            _report_progress(
                progress_callback,
                f"sync base embeddings text embeddings progress rows={end}/{text_total}",
            )

    entity_rows = new_entities[new_entities["id"].isin(entity_updated + entity_inserted)].copy()
    if not entity_rows.empty:
        entity_rows["title_description"] = entity_rows.apply(
            lambda row: transform_entity_row_for_embedding(row.to_dict())[
                "title_description"
            ],
            axis=1,
        )
        entity_total = len(entity_rows)
        _report_progress(
            progress_callback,
            (
                "sync base embeddings entity embeddings start "
                f"rows={entity_total} batch_size={BASE_EMBEDDING_BATCH_SIZE}"
            ),
        )
        for start, end, batch_rows in _iter_frame_batches(
            entity_rows, BASE_EMBEDDING_BATCH_SIZE
        ):
            _report_progress(
                progress_callback,
                f"sync base embeddings entity embeddings batch rows={start + 1}-{end}/{entity_total}",
            )
            embedding_started_at = perf_counter()
            entity_embeddings = model.embedding_batch(
                [
                    {"input": [row["title_description"]]}
                    for _, row in batch_rows.iterrows()
                ],
                concurrency=4,
            )
            embedding_seconds = perf_counter() - embedding_started_at

            documents = _build_vector_documents(batch_rows, entity_embeddings)
            vector_write_started_at = perf_counter()
            if not entity_full_rebuild:
                updated_batch_ids = [
                    str(document.id)
                    for document in documents
                    if document.id in entity_updated
                ]
                if updated_batch_ids:
                    entity_store.remove(updated_batch_ids)
            entity_store.load_documents(documents)
            vector_write_seconds = perf_counter() - vector_write_started_at

            _report_progress(
                progress_callback,
                (
                    "sync base embeddings entity embeddings batch timing "
                    f"rows={start + 1}-{end}/{entity_total} "
                    f"embedding_seconds={embedding_seconds:.2f} "
                    f"vector_write_seconds={vector_write_seconds:.2f}"
                ),
            )
            _report_progress(
                progress_callback,
                f"sync base embeddings entity embeddings progress rows={end}/{entity_total}",
            )

    return stats


def sync_community_full_content_embeddings(
    root: Path,
    *,
    old_community_reports: pd.DataFrame,
    new_community_reports: pd.DataFrame,
) -> dict[str, int]:
    """Synchronize community report full-content embeddings by stable ids."""
    community_deleted, community_updated, community_inserted = compute_changed_row_ids(
        old_community_reports,
        new_community_reports,
        compare_columns=["full_content"],
    )

    stats = {
        "community_deleted": len(community_deleted),
        "community_updated": len(community_updated),
        "community_inserted": len(community_inserted),
    }

    if not any(stats.values()):
        return stats

    config = load_config(root_dir=root)
    model_config = config.get_embedding_model_config(config.embed_text.embedding_model_id)
    model = create_embedding(model_config)
    community_full_rebuild = _is_full_vector_rebuild(
        old_frame=old_community_reports,
        new_frame=new_community_reports,
        deleted_ids=community_deleted,
        updated_ids=community_updated,
        inserted_ids=community_inserted,
    )

    community_store = create_vector_store(
        config.vector_store,
        config.vector_store.index_schema[community_full_content_embedding],
    )
    community_store.connect()
    if community_full_rebuild:
        community_store.create_index()
    else:
        _ensure_vector_store_ready(community_store)

    if community_deleted:
        community_store.remove(community_deleted)

    community_rows = new_community_reports[
        new_community_reports["id"].isin(community_updated + community_inserted)
    ]
    if not community_rows.empty:
        for _, _, batch_rows in _iter_frame_batches(
            community_rows, BASE_EMBEDDING_BATCH_SIZE
        ):
            community_embeddings = model.embedding_batch(
                [
                    {"input": [row["full_content"]]}
                    for _, row in batch_rows.iterrows()
                ],
                concurrency=4,
            )
            documents = _build_vector_documents(batch_rows, community_embeddings)
            if not community_full_rebuild:
                updated_batch_ids = [
                    str(document.id)
                    for document in documents
                    if document.id in community_updated
                ]
                if updated_batch_ids:
                    community_store.remove(updated_batch_ids)
            community_store.load_documents(documents)

    return stats


def run_community_rebuild(root: Path) -> None:
    """Rebuild only communities and reports on top of the already-updated base tables."""
    config = load_config(root_dir=root)
    config.workflows = ["create_communities", "create_community_reports"]
    asyncio.run(
        api.build_index(
            config=config,
            method="standard",
            is_update_run=False,
            callbacks=[ConsoleWorkflowCallbacks(verbose=True)],
            additional_context=None,
            verbose=True,
            input_documents=None,
        )
    )


def run_strict_update(root: Path, delta_path: Path) -> None:
    log_path = _resolve_log_path(root)
    overall_started_at = _log_stage_start(log_path, "strict-update")
    settings = load_project_settings(root)
    if settings.neo4j is None:
        raise RuntimeError("Neo4j settings are required for strict update")

    state_paths = StrictStatePaths.from_root(root)
    delta_document = _load_json(delta_path)
    current_snapshot = _load_json(Path(delta_document["snapshot_path"]))

    previous_snapshot_path = delta_document.get("previous_snapshot_path")
    if previous_snapshot_path:
        previous_snapshot = _load_json(Path(previous_snapshot_path))
    else:
        previous_snapshot = {"employees": {}}

    changed_employee_ids = sorted(delta_document.get("changed_employee_ids", []))
    deleted_employee_ids = sorted(delta_document.get("deleted_employee_ids", []))
    _write_log(
        log_path,
        f"Delta summary: changed={len(changed_employee_ids)} deleted={len(deleted_employee_ids)} delta={delta_path}",
    )

    if not changed_employee_ids and not deleted_employee_ids:
        write_applied_delta(
            state_paths,
            {
                "run_id": delta_document["run_id"],
                "snapshot_path": delta_document["snapshot_path"],
                "delta_path": str(delta_path),
                "status": "no_changes",
            },
        )
        _log_stage_end(log_path, "strict-update", overall_started_at, "no changes, skipped")
        return

    anchors_started_at = _log_stage_start(log_path, "load anchor membership")
    anchor_membership = read_anchor_membership(state_paths)
    _log_stage_end(
        log_path,
        "load anchor membership",
        anchors_started_at,
        f"rows={len(anchor_membership)}",
    )

    affected_anchor_keys = collect_affected_anchor_keys(
        previous_snapshot=previous_snapshot,
        current_snapshot=current_snapshot,
        changed_employee_ids=changed_employee_ids,
        deleted_employee_ids=deleted_employee_ids,
    )
    closure_employee_ids = compute_closure_employee_ids(
        changed_employee_ids=changed_employee_ids,
        deleted_employee_ids=deleted_employee_ids,
        affected_anchor_keys=affected_anchor_keys,
        anchor_membership=anchor_membership,
    )
    _write_log(
        log_path,
        f"Scope summary: affected_anchors={len(affected_anchor_keys)} closure_employees={len(closure_employee_ids)}",
    )

    if not closure_employee_ids and not deleted_employee_ids:
        write_applied_delta(
            state_paths,
            {
                "run_id": delta_document["run_id"],
                "snapshot_path": delta_document["snapshot_path"],
                "delta_path": str(delta_path),
                "status": "noop_scope",
            },
        )
        _log_stage_end(log_path, "strict-update", overall_started_at, "empty closure, skipped")
        return

    read_started_at = _log_stage_start(log_path, "read scoped neo4j evidence")
    graph = read_graph_evidence_for_employee_ids(
        settings.neo4j,
        closure_employee_ids,
        settings.flags,
    )
    _log_stage_end(
        log_path,
        "read scoped neo4j evidence",
        read_started_at,
        f"employees={len(graph.get('employees', []))}",
    )

    build_started_at = _log_stage_start(log_path, "build replacement slices")
    text_units = build_text_units(graph)
    entities = build_entity_rows(graph, text_units)
    entity_lookup = build_entity_lookup(entities)
    relationships = build_relationship_rows(graph, entity_lookup, text_units)
    _log_stage_end(
        log_path,
        "build replacement slices",
        build_started_at,
        f"entities={len(entities)} relationships={len(relationships)} text_units={len(text_units)}",
    )

    replacement_entities = pd.DataFrame(
        [asdict(entity) for entity in entities],
        columns=ENTITY_COLUMNS,
    )
    replacement_relationships = pd.DataFrame(
        [asdict(relationship) for relationship in relationships],
        columns=RELATIONSHIP_COLUMNS,
    )
    replacement_text_units = pd.DataFrame(
        [asdict(text_unit) for text_unit in text_units],
        columns=TEXT_UNIT_COLUMNS,
    )
    replacement_entities, replacement_relationships, replacement_text_units = (
        finalize_export_frames(
            replacement_entities,
            replacement_relationships,
            replacement_text_units,
        )
    )

    current_entities = _read_table_or_empty(settings.paths.entities_path, ENTITY_COLUMNS)
    current_relationships = _read_table_or_empty(
        settings.paths.relationships_path, RELATIONSHIP_COLUMNS
    )
    current_text_units = _read_table_or_empty(
        settings.paths.text_units_path, TEXT_UNIT_COLUMNS
    )

    ownership_started_at = _log_stage_start(log_path, "load ownership")
    ownership = read_row_ownership(state_paths)
    _log_stage_end(log_path, "load ownership", ownership_started_at, f"rows={len(ownership)}")
    owner_keys_to_replace = set(closure_employee_ids) | set(deleted_employee_ids)
    affected_anchor_values = {anchor_key for _, anchor_key in affected_anchor_keys}

    entity_ids_to_remove = ownership[
        (ownership["table_name"] == "entities")
        & (
            (
                (ownership["owner_kind"] == "employee")
                & ownership["owner_key"].isin(owner_keys_to_replace)
            )
            | (
                (ownership["owner_kind"] == "anchor")
                & ownership["owner_key"].isin(affected_anchor_values)
            )
        )
    ]["row_id"].tolist()
    relationship_ids_to_remove = ownership[
        (ownership["table_name"] == "relationships")
        & (ownership["owner_key"].isin(owner_keys_to_replace))
    ]["row_id"].tolist()
    text_unit_ids_to_remove = ownership[
        (ownership["table_name"] == "text_units")
        & (ownership["owner_key"].isin(owner_keys_to_replace))
    ]["row_id"].tolist()

    merged_entities = _merge_frames(
        current_entities[~current_entities["id"].isin(entity_ids_to_remove)],
        replacement_entities,
    )
    merged_relationships = _merge_frames(
        current_relationships[
            ~current_relationships["id"].isin(relationship_ids_to_remove)
        ],
        replacement_relationships,
    )
    merged_text_units = _merge_frames(
        current_text_units[~current_text_units["id"].isin(text_unit_ids_to_remove)],
        replacement_text_units,
    )

    finalize_started_at = _log_stage_start(log_path, "finalize export frames")
    final_entities, final_relationships, final_text_units = finalize_export_frames(
        merged_entities,
        merged_relationships,
        merged_text_units,
    )
    _log_stage_end(
        log_path,
        "finalize export frames",
        finalize_started_at,
        f"entities={len(final_entities)} relationships={len(final_relationships)} text_units={len(final_text_units)}",
    )

    write_started_at = _log_stage_start(log_path, "write export tables")
    write_export_tables(root, final_entities, final_relationships, final_text_units)
    _log_stage_end(log_path, "write export tables", write_started_at)

    state_started_at = _log_stage_start(log_path, "write strict update state")
    write_row_ownership(
        state_paths,
        _build_row_ownership(final_entities, final_relationships, final_text_units),
    )
    write_anchor_membership(state_paths, _build_anchor_membership(current_snapshot))
    write_applied_delta(
        state_paths,
        {
            "run_id": delta_document["run_id"],
            "snapshot_path": delta_document["snapshot_path"],
            "delta_path": str(delta_path),
        },
    )
    _log_stage_end(log_path, "write strict update state", state_started_at)

    embeddings_started_at = _log_stage_start(log_path, "sync base embeddings")
    embedding_stats = sync_base_embeddings(
        root,
        old_entities=current_entities,
        new_entities=final_entities,
        old_text_units=current_text_units,
        new_text_units=final_text_units,
        progress_callback=lambda message: _write_log(log_path, message),
    )
    if embedding_stats is None:
        embedding_stats = {
            "text_deleted": 0,
            "text_updated": 0,
            "text_inserted": 0,
            "entity_deleted": 0,
            "entity_updated": 0,
            "entity_inserted": 0,
        }
    _log_stage_end(
        log_path,
        "sync base embeddings",
        embeddings_started_at,
        (
            f"text(+{embedding_stats['text_inserted']}/~{embedding_stats['text_updated']}/-{embedding_stats['text_deleted']}) "
            f"entity(+{embedding_stats['entity_inserted']}/~{embedding_stats['entity_updated']}/-{embedding_stats['entity_deleted']})"
        ),
    )

    community_reports_before_rebuild = _read_table_or_empty(
        settings.paths.output_dir / "community_reports.parquet",
        ["id", "full_content"],
    )
    community_started_at = _log_stage_start(log_path, "rebuild communities and reports")
    run_community_rebuild(root)
    _log_stage_end(log_path, "rebuild communities and reports", community_started_at)

    community_embedding_started_at = _log_stage_start(
        log_path, "sync community report embeddings"
    )
    community_embedding_stats = sync_community_full_content_embeddings(
        root,
        old_community_reports=community_reports_before_rebuild,
        new_community_reports=_read_table_or_empty(
            settings.paths.output_dir / "community_reports.parquet",
            ["id", "full_content"],
        ),
    )
    if community_embedding_stats is None:
        community_embedding_stats = {
            "community_deleted": 0,
            "community_updated": 0,
            "community_inserted": 0,
        }
    _log_stage_end(
        log_path,
        "sync community report embeddings",
        community_embedding_started_at,
        (
            f"community(+{community_embedding_stats['community_inserted']}/"
            f"~{community_embedding_stats['community_updated']}/"
            f"-{community_embedding_stats['community_deleted']})"
        ),
    )
    _log_stage_end(log_path, "strict-update", overall_started_at, "success")
