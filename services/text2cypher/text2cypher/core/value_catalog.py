from __future__ import annotations

import re
import time
from difflib import SequenceMatcher

from neo4j import GraphDatabase, Query

from text2cypher.config import AppSettings


class ValueCatalogService:
    CATALOG_FIELDS = (
        ("Organization", "org_name"),
        ("Department", "department_name"),
        ("OrgUnit", "org_unit_name"),
        ("Position", "position_name"),
        ("Title", "title_name"),
    )

    def __init__(
        self,
        settings: AppSettings,
        *,
        driver_factory=GraphDatabase.driver,
        max_values_per_field: int = 500,
        clock=time.perf_counter,
    ) -> None:
        self._settings = settings
        self._driver_factory = driver_factory
        self._max_values_per_field = max_values_per_field
        self._cached_catalog: dict[str, list[str]] | None = None
        self._clock = clock

    def get_catalog(
        self,
        refresh: bool = False,
        timeout_seconds: float | None = None,
        question: str | None = None,
    ) -> dict[str, list[str]]:
        if self._cached_catalog is not None and not refresh:
            return _select_relevant_catalog(self._cached_catalog, question)

        deadline = None
        if timeout_seconds is not None:
            deadline = self._clock() + timeout_seconds

        driver = self._driver_factory(
            self._settings.neo4j.uri,
            auth=(self._settings.neo4j.username, self._settings.neo4j.password),
        )
        catalog: dict[str, list[str]] = {}
        try:
            with driver.session(database=self._settings.neo4j.database) as session:
                for label, property_name in self.CATALOG_FIELDS:
                    timeout = self._settings.neo4j.timeout_seconds
                    if deadline is not None:
                        remaining = deadline - self._clock()
                        if remaining <= 0:
                            raise TimeoutError("Value catalog loading exceeded the shared answer timeout budget")
                        timeout = min(timeout, remaining)
                    cypher = (
                        f"MATCH (n:`{label}`) "
                        f"WITH DISTINCT toString(n.`{property_name}`) AS value "
                        "WHERE value IS NOT NULL AND trim(value) <> '' "
                        "RETURN value ORDER BY value LIMIT $limit"
                    )
                    result = session.run(
                        Query(cypher, timeout=timeout),
                        limit=self._max_values_per_field,
                    )
                    catalog[f"{label}.{property_name}"] = [str(row["value"]) for row in result]
        finally:
            driver.close()

        self._cached_catalog = catalog
        return _select_relevant_catalog(catalog, question)


_GENERIC_BIGRAMS = {
    "公司",
    "集团",
    "人员",
    "员工",
    "哪些",
    "查询",
    "统计",
    "部门",
    "岗位",
}


def _select_relevant_catalog(
    catalog: dict[str, list[str]],
    question: str | None,
    *,
    max_values_per_field: int = 30,
) -> dict[str, list[str]]:
    if not question or not question.strip():
        return {key: list(values) for key, values in catalog.items()}

    selected: dict[str, list[str]] = {}
    for field, values in catalog.items():
        scored = [
            (score, value)
            for value in values
            if (score := _candidate_relevance_score(question, value)) >= 0.45
        ]
        if scored:
            selected[field] = [
                value
                for _score, value in sorted(scored, key=lambda item: (-item[0], item[1]))[:max_values_per_field]
            ]
    return selected


def _candidate_relevance_score(question: str, value: str) -> float:
    normalized_question = _normalize_text(question)
    normalized_value = _normalize_text(value)
    if not normalized_question or not normalized_value:
        return 0.0
    if normalized_value in normalized_question:
        return 1.0

    ascii_tokens = re.findall(r"[a-z0-9]{2,}", normalized_value)
    if any(token in normalized_question for token in ascii_tokens):
        return 0.95

    question_bigrams = {
        normalized_question[index : index + 2]
        for index in range(len(normalized_question) - 1)
        if normalized_question[index : index + 2] not in _GENERIC_BIGRAMS
    }
    if any(bigram in normalized_value for bigram in question_bigrams):
        return 0.7

    return SequenceMatcher(None, normalized_question, normalized_value).ratio()


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", str(value).casefold())
