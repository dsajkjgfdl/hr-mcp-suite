from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Protocol

from text2cypher.core.business_aliases import employee_filter_alias_values
from text2cypher.core.employee_query_models import (
    EmployeeFilterResolution,
    EmployeeQueryRequest,
)
from text2cypher.core.executor import CypherExecutor


INVALID_VALUES = ["未填写", "未知", "无", "N/A", "n/a"]


@dataclass(frozen=True)
class DimensionSpec:
    label: str
    property: str
    expandable: bool = False
    high_risk: bool = False
    exact_only: bool = False


@dataclass(frozen=True)
class CandidateLookupResult:
    values: list[str]
    truncated: bool = False


class CandidateProvider(Protocol):
    def __call__(
        self,
        *,
        dimension: str,
        source: str,
        spec: DimensionSpec,
        limit: int,
    ) -> list[str] | CandidateLookupResult:
        pass


DIMENSION_SPECS = {
    "titles": DimensionSpec("Title", "title_name", expandable=True),
    "departments": DimensionSpec("OrgUnit", "org_unit_name", high_risk=True),
    "positions": DimensionSpec("Position", "position_name", expandable=True),
    "subsidiaries": DimensionSpec("Employee", "current_org_name", high_risk=True),
    "majors": DimensionSpec("EducationExperience", "major", expandable=True),
    "projects": DimensionSpec("ProjectExperience", "project_name", high_risk=True),
    "performance_ratings": DimensionSpec(
        "PerformanceAssessment",
        "assessment_result",
        exact_only=True,
    ),
    "schools": DimensionSpec("EducationExperience", "school_name", high_risk=True),
}


class EmployeeFilterResolver:
    def __init__(
        self,
        *,
        executor: CypherExecutor | None = None,
        candidate_provider: CandidateProvider | None = None,
        max_candidates: int = 200,
    ) -> None:
        if executor is None and candidate_provider is None:
            raise ValueError("executor or candidate_provider is required")
        self._executor = executor
        self._candidate_provider = candidate_provider
        self._max_candidates = max_candidates

    def resolve(self, request: EmployeeQueryRequest) -> EmployeeFilterResolution:
        selected_values: dict[str, list[str]] = {}
        for dimension, sources in request.active_filters().items():
            spec = DIMENSION_SPECS[dimension]
            selected: list[str] = []
            for source in sources:
                lookup = self._candidates(
                    dimension=dimension,
                    source=source,
                    spec=spec,
                )
                resolved = _resolve_candidates(source, lookup, spec)
                if not resolved:
                    return EmployeeFilterResolution(
                        needs_clarification=True,
                        limitation=_limitation(dimension, source, lookup),
                    )
                for value in resolved:
                    if value not in selected:
                        selected.append(value)
            selected_values[dimension] = selected
        return EmployeeFilterResolution(selected_values=selected_values)

    def _candidates(
        self,
        *,
        dimension: str,
        source: str,
        spec: DimensionSpec,
    ) -> CandidateLookupResult:
        alias_values = employee_filter_alias_values(dimension, source)
        if alias_values:
            return self._alias_candidates(
                dimension=dimension,
                alias_values=alias_values,
                spec=spec,
            )

        limit = _candidate_limit(spec, self._max_candidates)
        if self._candidate_provider is not None:
            lookup = self._candidate_provider(
                dimension=dimension,
                source=source,
                spec=spec,
                limit=limit + 1,
            )
        else:
            lookup = self._query_candidates(source=source, spec=spec, limit=limit)
        return _normalize_lookup(lookup, source=source, limit=limit)

    def _alias_candidates(
        self,
        *,
        dimension: str,
        alias_values: tuple[str, ...],
        spec: DimensionSpec,
    ) -> CandidateLookupResult:
        selected: list[str] = []
        for alias_value in alias_values:
            if self._candidate_provider is not None:
                lookup = self._candidate_provider(
                    dimension=dimension,
                    source=alias_value,
                    spec=spec,
                    limit=2,
                )
            else:
                lookup = self._query_candidates(source=alias_value, spec=spec, limit=1)
            normalized = _normalize_lookup(lookup, source=alias_value, limit=1)
            exact = [
                candidate
                for candidate in normalized.values
                if _normalize(candidate) == _normalize(alias_value)
            ]
            if not exact:
                return CandidateLookupResult(values=[])
            selected.append(exact[0])
        return CandidateLookupResult(values=list(dict.fromkeys(selected)))

    def _query_candidates(
        self,
        *,
        source: str,
        spec: DimensionSpec,
        limit: int,
    ) -> CandidateLookupResult:
        assert self._executor is not None
        cypher = (
            f"MATCH (n:`{spec.label}`) "
            f"WITH DISTINCT trim(toString(n.`{spec.property}`)) AS value "
            "WHERE value <> '' "
            "AND NOT value IN $invalid_values "
            "AND any(term IN $search_terms WHERE toLower(value) CONTAINS toLower(term) "
            "OR toLower(term) CONTAINS toLower(value)) "
            "WITH value, CASE WHEN toLower(value) = toLower($source) THEN 0 ELSE 1 END AS exact_rank "
            "RETURN value ORDER BY exact_rank, value LIMIT $limit"
        )
        result = self._executor.execute(
            cypher,
            max_rows=limit + 1,
            parameters={
                "invalid_values": INVALID_VALUES,
                "search_terms": [source],
                "source": source,
                "limit": limit + 1,
            },
        )
        values = [str(record["value"]) for record in result.records if record.get("value")]
        return CandidateLookupResult(values=values, truncated=len(values) > limit)


def _resolve_candidates(
    source: str,
    lookup: CandidateLookupResult,
    spec: DimensionSpec,
) -> list[str]:
    candidates = lookup.values
    exact = [candidate for candidate in candidates if _normalize(candidate) == _normalize(source)]
    if exact:
        return exact[:1]
    if spec.exact_only:
        return []
    if lookup.truncated:
        return []
    if spec.high_risk:
        return candidates if len(candidates) == 1 else []
    if spec.expandable:
        return candidates
    return candidates[:1]


def _normalize(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _candidate_limit(spec: DimensionSpec, max_candidates: int) -> int:
    if spec.exact_only:
        return 1
    if spec.high_risk:
        return 2
    return max_candidates


def _normalize_lookup(
    lookup: list[str] | CandidateLookupResult,
    *,
    source: str,
    limit: int,
) -> CandidateLookupResult:
    raw_values = lookup.values if isinstance(lookup, CandidateLookupResult) else lookup
    values = list(
        dict.fromkeys(str(value).strip() for value in raw_values if str(value).strip())
    )
    exact_values = [value for value in values if _normalize(value) == _normalize(source)]
    related_values = [value for value in values if _normalize(value) != _normalize(source)]
    values = [*exact_values, *related_values]
    truncated = (
        lookup.truncated if isinstance(lookup, CandidateLookupResult) else False
    ) or len(values) > limit
    return CandidateLookupResult(values=values[:limit], truncated=truncated)


def _limitation(
    dimension: str,
    source: str,
    lookup: CandidateLookupResult,
) -> str:
    candidates = lookup.values
    if lookup.truncated:
        return f"“{source}”匹配到的{dimension}标准值范围过宽，请补充更具体的筛选条件。"
    if not candidates:
        return f"未找到“{source}”对应的{dimension}标准值，请确认后再查询。"
    displayed = "、".join(candidates[:3])
    return f"“{source}”可能对应多个{dimension}标准值：{displayed}，请确认查询口径。"
