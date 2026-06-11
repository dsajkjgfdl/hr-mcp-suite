from __future__ import annotations

import logging
import time

from text2cypher.core.employee_filter_resolver import EmployeeFilterResolver
from text2cypher.core.employee_query_builder import EmployeePresetCypherBuilder
from text2cypher.core.employee_query_models import (
    EmployeeCard,
    EmployeeQueryPagination,
    EmployeeQueryRequest,
    EmployeeQueryResult,
    EmployeeQueryStatement,
)
from text2cypher.core.executor import CypherExecutor
from text2cypher.core.validator import CypherValidator

logger = logging.getLogger(__name__)

SCOPE = {
    "current_employees_only": True,
    "performance_scope": "latest",
    "project_scope": "all_history",
}


class EmployeePresetQueryService:
    def __init__(
        self,
        *,
        resolver: EmployeeFilterResolver,
        builder: EmployeePresetCypherBuilder,
        validator: CypherValidator,
        executor: CypherExecutor,
        clock=time.perf_counter,
    ) -> None:
        self._resolver = resolver
        self._builder = builder
        self._validator = validator
        self._executor = executor
        self._clock = clock

    def query(self, request: EmployeeQueryRequest) -> EmployeeQueryResult:
        started = self._clock()
        resolution_ms = 0.0
        selected_values: dict[str, list[str]] = {}
        try:
            resolution_started = self._clock()
            resolution = self._resolver.resolve(request)
            resolution_ms = _elapsed_ms(self._clock, resolution_started)
            if resolution.needs_clarification:
                return self._result(
                    request=request,
                    status="needs_clarification",
                    answerable=False,
                    limitation=resolution.limitation,
                    selected_values=resolution.selected_values,
                    timing={
                        "resolution_ms": resolution_ms,
                        "total_ms": _elapsed_ms(self._clock, started),
                    },
                )

            selected_values = resolution.selected_values
            filter_started = self._clock()
            page_statement = self._builder.build_page_query(
                selected_values=selected_values,
                offset=request.offset,
                limit=request.limit,
            )
            page_records = self._execute(
                page_statement,
                max_rows=request.limit + 1,
            )
            filter_ms = _elapsed_ms(self._clock, filter_started)
            employee_ids = [
                str(record["employee_id"])
                for record in page_records
                if record.get("employee_id") is not None
            ]
            has_more = len(employee_ids) > request.limit
            page_ids = employee_ids[: request.limit]
            if not page_ids:
                return self._result(
                    request=request,
                    status="success",
                    answerable=True,
                    selected_values=selected_values,
                    timing={
                        "resolution_ms": resolution_ms,
                        "filter_query_ms": filter_ms,
                        "card_query_ms": 0.0,
                        "total_ms": _elapsed_ms(self._clock, started),
                    },
                )

            card_started = self._clock()
            card_statement = self._builder.build_card_query(
                employee_ids=page_ids,
                selected_values=selected_values,
            )
            card_records = self._execute(card_statement, max_rows=request.limit)
            card_ms = _elapsed_ms(self._clock, card_started)
            employees = [EmployeeCard.model_validate(record) for record in card_records]
            return self._result(
                request=request,
                status="success",
                answerable=True,
                selected_values=selected_values,
                employees=employees,
                has_more=has_more,
                timing={
                    "resolution_ms": resolution_ms,
                    "filter_query_ms": filter_ms,
                    "card_query_ms": card_ms,
                    "total_ms": _elapsed_ms(self._clock, started),
                },
            )
        except Exception as exc:
            logger.warning("Employee preset query failed: %s", exc, exc_info=True)
            return self._result(
                request=request,
                status="query_failed",
                answerable=False,
                limitation="员工筛选查询执行失败，请稍后重试或联系管理员。",
                selected_values=selected_values,
                timing={
                    "resolution_ms": resolution_ms,
                    "total_ms": _elapsed_ms(self._clock, started),
                },
            )

    def _execute(
        self,
        statement: EmployeeQueryStatement,
        *,
        max_rows: int,
    ) -> list[dict]:
        validation = self._validator.validate(
            statement.cypher,
            parameters=statement.parameters,
        )
        if not validation.valid:
            raise ValueError(validation.error or "Cypher validation failed")
        execution = self._executor.execute_validated(
            validation.normalized_cypher,
            max_rows=max_rows,
            parameters=statement.parameters,
        )
        return execution.records

    @staticmethod
    def _result(
        *,
        request: EmployeeQueryRequest,
        status: str,
        answerable: bool,
        selected_values: dict[str, list[str]] | None = None,
        employees: list[EmployeeCard] | None = None,
        has_more: bool = False,
        limitation: str | None = None,
        timing: dict[str, float] | None = None,
    ) -> EmployeeQueryResult:
        employee_cards = employees or []
        return EmployeeQueryResult(
            status=status,
            answerable=answerable,
            scope=SCOPE,
            selected_values=selected_values or {},
            employees=employee_cards,
            pagination=EmployeeQueryPagination(
                offset=request.offset,
                limit=request.limit,
                returned_count=len(employee_cards),
                has_more=has_more,
            ),
            limitation=limitation,
            timing=timing or {},
        )


def _elapsed_ms(clock, started: float) -> float:
    return round((clock() - started) * 1000, 3)
