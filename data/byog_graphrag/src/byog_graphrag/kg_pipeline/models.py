"""Core models for the HR knowledge graph pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def _normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _normalize_value(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_normalize_value(item) for item in value]
    return value


@dataclass(slots=True)
class EmployeeProfile:
    """Canonical employee profile assembled from MySQL HR tables."""

    employee_id: str
    employee_name: str | None = None
    org_name: str | None = None
    gender: str | None = None
    age: int | float | None = None
    age_band: str | None = None
    birth_date: str | None = None
    hire_date: str | None = None
    tenure_years: float | None = None
    marital_status: str | None = None
    native_place: str | None = None
    ethnicity: str | None = None
    political_status: str | None = None
    confidential_flag: str | None = None
    current_department_name: str | None = None
    current_position_name: str | None = None
    current_center_name: str | None = None
    current_org_path: str | None = None
    current_org_unit_name: str | None = None
    current_org_path_levels: list[str] = field(default_factory=list)
    educations: list[dict[str, Any]] = field(default_factory=list)
    work_experiences: list[dict[str, Any]] = field(default_factory=list)
    titles: list[dict[str, Any]] = field(default_factory=list)
    qualifications: list[dict[str, Any]] = field(default_factory=list)
    honors: list[dict[str, Any]] = field(default_factory=list)
    social_relations: list[dict[str, Any]] = field(default_factory=list)
    contracts: list[dict[str, Any]] = field(default_factory=list)
    performance_records: list[dict[str, Any]] = field(default_factory=list)
    change_records: list[dict[str, Any]] = field(default_factory=list)
    projects: list[dict[str, Any]] = field(default_factory=list)

    def to_snapshot_payload(self) -> dict[str, Any]:
        """Return a normalized payload for stable hashing and snapshotting."""
        return _normalize_value(asdict(self))


@dataclass(slots=True)
class ProfileDelta:
    """Result of comparing the current employee snapshot to a prior snapshot."""

    changed_employee_ids: list[str] = field(default_factory=list)
    deleted_employee_ids: list[str] = field(default_factory=list)
    unchanged_employee_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProfileDeltaDocument:
    """Persisted delta payload shared by downstream strict update flows."""

    run_id: str
    changed_employee_ids: list[str] = field(default_factory=list)
    deleted_employee_ids: list[str] = field(default_factory=list)
    unchanged_employee_ids: list[str] = field(default_factory=list)
    snapshot_path: str | None = None
    previous_snapshot_path: str | None = None
    generated_at: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """Return a JSON-serializable payload."""
        return asdict(self)


@dataclass(slots=True)
class CypherStatement:
    """A Cypher statement paired with query parameters."""

    query: str
    parameters: dict[str, Any]
