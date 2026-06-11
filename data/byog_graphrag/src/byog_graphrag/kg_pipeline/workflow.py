"""High-level workflow helpers for HR profile generation and sync preparation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import EmployeeProfile, ProfileDelta, ProfileDeltaDocument
from .mysql_source import MySQLEmployeeSource, assemble_profiles_from_rows
from .profile_builder import (
    build_profile_snapshot,
    detect_profile_delta,
    write_profile_artifacts,
    write_profile_delta,
)


@dataclass(slots=True)
class ProfilePreparationResult:
    """Result payload for employee profile preparation."""

    profiles: list[EmployeeProfile]
    changed_profiles: list[EmployeeProfile]
    current_snapshot: dict[str, Any]
    delta: ProfileDelta
    delta_document: ProfileDeltaDocument | None = None


def load_snapshot(snapshot_path: Path) -> dict[str, Any] | None:
    """Load a previously persisted snapshot file if it exists."""
    if not snapshot_path.exists():
        return None
    return json.loads(snapshot_path.read_text(encoding="utf-8"))


def prepare_profile_artifacts_from_mysql(
    source: MySQLEmployeeSource,
    output_dir: Path,
    metadata_path: Path,
    snapshot_path: Path,
    previous_snapshot: dict[str, Any] | None = None,
    incremental_output_dir: Path | None = None,
    incremental_metadata_path: Path | None = None,
    delta_path: Path | None = None,
    run_id: str | None = None,
    employee_ids: list[str] | None = None,
) -> ProfilePreparationResult:
    """Fetch rows from MySQL and materialize profile artifacts."""
    rows_by_table = source.fetch_rows_by_table(employee_ids)
    return prepare_profile_artifacts_from_rows(
        rows_by_table=rows_by_table,
        output_dir=output_dir,
        metadata_path=metadata_path,
        snapshot_path=snapshot_path,
        previous_snapshot=previous_snapshot,
        incremental_output_dir=incremental_output_dir,
        incremental_metadata_path=incremental_metadata_path,
        delta_path=delta_path,
        run_id=run_id,
    )


def prepare_profile_artifacts_from_rows(
    rows_by_table: dict[str, list[dict[str, Any]]],
    output_dir: Path,
    metadata_path: Path,
    snapshot_path: Path,
    previous_snapshot: dict[str, Any] | None = None,
    incremental_output_dir: Path | None = None,
    incremental_metadata_path: Path | None = None,
    delta_path: Path | None = None,
    run_id: str | None = None,
) -> ProfilePreparationResult:
    """Assemble profiles, persist artifacts, and compute employee-level delta."""
    profiles = assemble_profiles_from_rows(rows_by_table)
    current_snapshot = build_profile_snapshot(profiles)
    delta = detect_profile_delta(current_snapshot, previous_snapshot)

    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    write_profile_artifacts(profiles, output_dir, metadata_path, snapshot_path)

    delta_document = None
    if delta_path and run_id:
        previous_snapshot_path = None
        if previous_snapshot is not None:
            previous_snapshot_path = snapshot_path.with_suffix(".previous.json")
            previous_snapshot_path.write_text(
                json.dumps(previous_snapshot, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
        delta_document = write_profile_delta(
            delta,
            delta_path,
            run_id=run_id,
            snapshot_path=snapshot_path,
            previous_snapshot_path=previous_snapshot_path,
        )

    changed_profiles = [
        profile
        for profile in profiles
        if profile.employee_id in set(delta.changed_employee_ids)
    ]

    if incremental_output_dir and incremental_metadata_path:
        incremental_metadata_path.parent.mkdir(parents=True, exist_ok=True)
        incremental_snapshot_path = incremental_metadata_path.with_suffix(".snapshot.json")
        write_profile_artifacts(
            changed_profiles,
            incremental_output_dir,
            incremental_metadata_path,
            incremental_snapshot_path,
        )

    return ProfilePreparationResult(
        profiles=profiles,
        changed_profiles=changed_profiles,
        current_snapshot=current_snapshot,
        delta=delta,
        delta_document=delta_document,
    )
