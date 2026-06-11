from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


FILTER_DIMENSIONS = (
    "titles",
    "departments",
    "positions",
    "subsidiaries",
    "majors",
    "projects",
    "performance_ratings",
    "schools",
)


class EmployeeQueryRequest(BaseModel):
    titles: list[str] = Field(default_factory=list)
    departments: list[str] = Field(default_factory=list)
    positions: list[str] = Field(default_factory=list)
    subsidiaries: list[str] = Field(default_factory=list)
    majors: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    performance_ratings: list[str] = Field(default_factory=list)
    schools: list[str] = Field(default_factory=list)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)

    @field_validator(*FILTER_DIMENSIONS, mode="before")
    @classmethod
    def normalize_dimension_values(cls, value: object) -> list[str]:
        values = value if isinstance(value, list) else []
        return list(
            dict.fromkeys(
                str(item).strip()
                for item in values
                if item is not None and str(item).strip()
            )
        )

    @model_validator(mode="after")
    def require_filter(self) -> "EmployeeQueryRequest":
        if not self.active_filters():
            raise ValueError("at least one employee filter is required")
        return self

    def active_filters(self) -> dict[str, list[str]]:
        return {
            name: list(getattr(self, name))
            for name in FILTER_DIMENSIONS
            if getattr(self, name)
        }


class EmployeeFilterResolution(BaseModel):
    selected_values: dict[str, list[str]] = Field(default_factory=dict)
    needs_clarification: bool = False
    limitation: str | None = None


class EmployeeQueryStatement(BaseModel):
    cypher: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class EmployeeCard(BaseModel):
    employee_id: str
    name: str
    current_subsidiary: str | None = None
    current_department: str | None = None
    current_position: str | None = None
    titles: list[str] = Field(default_factory=list)
    matched_evidence: dict[str, Any] = Field(default_factory=dict)


class EmployeeQueryPagination(BaseModel):
    offset: int
    limit: int
    returned_count: int
    has_more: bool


class EmployeeQueryResult(BaseModel):
    status: Literal[
        "success",
        "needs_clarification",
        "invalid_request",
        "query_failed",
    ]
    answerable: bool
    scope: dict[str, Any] = Field(default_factory=dict)
    selected_values: dict[str, list[str]] = Field(default_factory=dict)
    employees: list[EmployeeCard] = Field(default_factory=list)
    pagination: EmployeeQueryPagination
    limitation: str | None = None
    timing: dict[str, float] = Field(default_factory=dict)
