from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path

import pandas as pd

from byog_graphrag.models import EntityRow, RelationshipRow, TextUnitRow

ENTITY_COLUMNS = [
    "id",
    "human_readable_id",
    "title",
    "type",
    "description",
    "text_unit_ids",
    "frequency",
    "degree",
]

RELATIONSHIP_COLUMNS = [
    "id",
    "human_readable_id",
    "source",
    "target",
    "description",
    "weight",
    "combined_degree",
    "text_unit_ids",
]

TEXT_UNIT_COLUMNS = [
    "id",
    "human_readable_id",
    "text",
    "n_tokens",
    "document_id",
    "entity_ids",
    "relationship_ids",
    "covariate_ids",
]

CSV_ENCODING = "utf-8-sig"


def _deduplicate_rows_by_id(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep the last row for each stable id so replacement slices override old slices."""
    if frame.empty or "id" not in frame.columns:
        return frame.reset_index(drop=True).copy()
    return frame.drop_duplicates(subset=["id"], keep="last").reset_index(drop=True)


def finalize_export_tables(
    entities: list[EntityRow],
    relationships: list[RelationshipRow],
    text_units: list[TextUnitRow],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    adjacency: dict[str, set[str]] = defaultdict(set)
    frequency: Counter[str] = Counter()

    for relationship in relationships:
        adjacency[relationship.source].add(relationship.target)
        adjacency[relationship.target].add(relationship.source)
        frequency[relationship.source] += 1
        frequency[relationship.target] += 1

    connected_titles = {title for title, neighbors in adjacency.items() if neighbors}
    kept_entities: list[EntityRow] = []
    for entity in entities:
        if entity.title not in connected_titles:
            continue
        kept_entities.append(
            replace(
                entity,
                human_readable_id=len(kept_entities),
                frequency=max(frequency.get(entity.title, 0), 1),
                degree=len(adjacency[entity.title]),
            )
        )

    degree_map = {entity.title: entity.degree for entity in kept_entities}
    kept_titles = set(degree_map)
    kept_relationships: list[RelationshipRow] = []
    for relationship in relationships:
        if relationship.source not in kept_titles or relationship.target not in kept_titles:
            continue
        kept_relationships.append(
            replace(
                relationship,
                human_readable_id=len(kept_relationships),
                combined_degree=degree_map[relationship.source] + degree_map[relationship.target],
            )
        )

    text_unit_entities: dict[str, list[str]] = defaultdict(list)
    text_unit_relationships: dict[str, list[str]] = defaultdict(list)

    for entity in kept_entities:
        for text_unit_id in entity.text_unit_ids:
            text_unit_entities[text_unit_id].append(entity.id)

    for relationship in kept_relationships:
        for text_unit_id in relationship.text_unit_ids:
            text_unit_relationships[text_unit_id].append(relationship.id)

    kept_text_units: list[TextUnitRow] = []
    for row in text_units:
        if row.id not in text_unit_entities and row.id not in text_unit_relationships:
            continue
        kept_text_units.append(
            replace(
                row,
                entity_ids=sorted(set(text_unit_entities[row.id])),
                relationship_ids=sorted(set(text_unit_relationships[row.id])),
            )
        )

    entities_df = pd.DataFrame([asdict(entity) for entity in kept_entities], columns=ENTITY_COLUMNS)
    relationships_df = pd.DataFrame(
        [asdict(relationship) for relationship in kept_relationships],
        columns=RELATIONSHIP_COLUMNS,
    )
    text_units_df = pd.DataFrame(
        [asdict(text_unit) for text_unit in kept_text_units],
        columns=TEXT_UNIT_COLUMNS,
    )
    return entities_df, relationships_df, text_units_df


def finalize_export_frames(
    entities_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    text_units_df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Finalize DataFrame-based export slices and reassign stable sequential ids."""
    entities_df = _deduplicate_rows_by_id(entities_df)
    relationships_df = _deduplicate_rows_by_id(relationships_df)
    text_units_df = _deduplicate_rows_by_id(text_units_df)

    entities = [EntityRow(**row) for row in entities_df.to_dict(orient="records")]
    relationships = [
        RelationshipRow(**row) for row in relationships_df.to_dict(orient="records")
    ]
    text_units = [TextUnitRow(**row) for row in text_units_df.to_dict(orient="records")]

    final_entities, final_relationships, final_text_units = finalize_export_tables(
        entities,
        relationships,
        text_units,
    )

    final_entities = final_entities.sort_values(["type", "title", "id"]).reset_index(
        drop=True
    )
    final_entities["human_readable_id"] = final_entities.index

    final_relationships = final_relationships.sort_values(
        ["source", "target", "id"]
    ).reset_index(drop=True)
    final_relationships["human_readable_id"] = final_relationships.index

    final_text_units = final_text_units.sort_values(["id"]).reset_index(drop=True)
    final_text_units["human_readable_id"] = final_text_units.index

    return final_entities, final_relationships, final_text_units


def _write_csv_mirror(output_dir: Path, table_name: str, df: pd.DataFrame) -> None:
    df.to_csv(output_dir / f"{table_name}.csv", index=False, encoding=CSV_ENCODING)


def write_export_tables(
    root: Path,
    entities_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    text_units_df: pd.DataFrame,
) -> None:
    output_dir = root / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    entities_df.to_parquet(output_dir / "entities.parquet", index=False)
    relationships_df.to_parquet(output_dir / "relationships.parquet", index=False)
    text_units_df.to_parquet(output_dir / "text_units.parquet", index=False)
    _write_csv_mirror(output_dir, "entities", entities_df)
    _write_csv_mirror(output_dir, "relationships", relationships_df)
    _write_csv_mirror(output_dir, "text_units", text_units_df)


def mirror_parquet_tables_to_csv(root: Path, table_names: list[str]) -> None:
    output_dir = root / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    for table_name in table_names:
        parquet_path = output_dir / f"{table_name}.parquet"
        if not parquet_path.exists():
            raise FileNotFoundError(f"Missing parquet table: {parquet_path}")
        _write_csv_mirror(output_dir, table_name, pd.read_parquet(parquet_path))
