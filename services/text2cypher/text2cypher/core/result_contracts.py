from __future__ import annotations

from typing import Any

from text2cypher.core.models import ExecutionResult


RECOMMENDATION_RESULT_FIELDS = (
    "employee_id",
    "employee_name",
    "current_position",
    "current_department",
    "current_org",
    "tenure_years",
    "degrees",
    "schools",
    "majors",
    "title_names",
    "related_project_experiences",
)

_RECOMMENDATION_LIST_FIELDS = {
    "degrees",
    "schools",
    "majors",
    "title_names",
    "related_project_experiences",
}

_RECOMMENDATION_FIELD_ALIASES = {
    "employee_id": ("employee_id", "employee_no", "employee_number", "staff_id", "id"),
    "employee_name": ("employee_name", "name"),
    "current_position": ("current_position", "position_name", "position"),
    "current_department": ("current_department", "department_name", "department"),
    "current_org": ("current_org", "org_name", "organization_name", "organization", "company_name", "company"),
    "tenure_years": ("tenure_years", "years_of_service", "service_years"),
    "degrees": ("degrees", "degree"),
    "schools": ("schools", "school_name", "school"),
    "majors": ("majors", "major"),
    "title_names": ("title_names", "title_name", "title"),
    "related_project_experiences": ("related_project_experiences", "project_experiences", "projects"),
}


def normalize_recommendation_execution(execution: ExecutionResult) -> ExecutionResult:
    records = [_normalize_recommendation_record(record) for record in execution.records]
    missing_employee_name = any(not str(record.get("employee_name") or "").strip() for record in records)

    quality_issue = execution.quality_issue
    if records and missing_employee_name and not quality_issue:
        quality_issue = "推荐结果缺少统一推荐结果字段 employee_name"

    return execution.model_copy(
        update={
            "columns": list(RECOMMENDATION_RESULT_FIELDS),
            "records": records,
            "quality_issue": quality_issue,
        }
    )


def _normalize_recommendation_record(record: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for field in RECOMMENDATION_RESULT_FIELDS:
        value = _first_present_value(record, _RECOMMENDATION_FIELD_ALIASES[field])
        if field in _RECOMMENDATION_LIST_FIELDS:
            normalized[field] = _as_list(value)
        else:
            normalized[field] = value
    return normalized


def _first_present_value(record: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for alias in aliases:
        if alias in record and record[alias] is not None:
            return record[alias]
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]
