from __future__ import annotations

import logging

from neo4j import GraphDatabase, Query

from text2cypher.config import AppSettings
from text2cypher.core.models import ExecutionResult
from text2cypher.core.result_quality import find_missing_dimension_quality_issue
from text2cypher.core.validator import CypherValidator

logger = logging.getLogger(__name__)


class CypherExecutor:
    def __init__(
        self,
        settings: AppSettings,
        *,
        validator: CypherValidator,
        driver_factory=GraphDatabase.driver,
    ) -> None:
        self._settings = settings
        self._validator = validator
        self._driver_factory = driver_factory

    def execute(
        self,
        cypher: str,
        max_rows: int = 100,
        parameters: dict[str, object] | None = None,
    ) -> ExecutionResult:
        logger.debug("execute: cypher=%r, max_rows=%s", cypher, max_rows)
        validation = (
            self._validator.validate(cypher, parameters=parameters)
            if parameters
            else self._validator.validate(cypher)
        )
        if not validation.valid:
            logger.warning("execute -> validation failed, raising ValueError: %s", validation.error)
            raise ValueError(validation.error or "Cypher validation failed")

        return self.execute_validated(
            validation.normalized_cypher,
            max_rows=max_rows,
            parameters=parameters,
        )

    def execute_validated(
        self,
        cypher: str,
        max_rows: int = 100,
        timeout_seconds: float | None = None,
        parameters: dict[str, object] | None = None,
    ) -> ExecutionResult:
        logger.debug("execute_validated: cypher=%r, max_rows=%s", cypher, max_rows)
        timeout = self._settings.neo4j.timeout_seconds
        if timeout_seconds is not None:
            timeout = min(timeout, max(timeout_seconds, 0.001))
        driver = self._driver_factory(
            self._settings.neo4j.uri,
            auth=(self._settings.neo4j.username, self._settings.neo4j.password),
        )
        try:
            with driver.session(database=self._settings.neo4j.database) as session:
                query = Query(cypher, timeout=timeout)
                result = session.run(query, parameters) if parameters else session.run(query)
                rows = []
                for row in result:
                    rows.append(dict(row))
                    if len(rows) > max_rows:
                        break
        finally:
            driver.close()

        execution = ExecutionResult(
            normalized_cypher=cypher,
            columns=list(rows[0].keys()) if rows else [],
            records=rows[:max_rows],
            truncated=len(rows) > max_rows,
        )
        execution.quality_issue = find_missing_dimension_quality_issue(execution)
        logger.info("execute_validated -> %d rows, columns=%s, truncated=%s, quality_issue=%s",
                      len(execution.records), execution.columns, execution.truncated, execution.quality_issue)
        return execution
