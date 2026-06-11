from __future__ import annotations

import logging

from pydantic import ValidationError

from text2cypher.adapters.mcp.call_logging import log_mcp_tool_call
from text2cypher.core.employee_query_models import EmployeeQueryPagination, EmployeeQueryRequest

logger = logging.getLogger(__name__)


def _dump(value):
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump()
    return value


def _public_answer_question_payload(value):
    payload = _dump(value)
    if not isinstance(payload, dict):
        return payload

    debug_keys = {"generation", "validation"}
    if not (debug_keys & payload.keys()) and not isinstance(payload.get("execution"), dict):
        return payload

    public_keys = [
        "status",
        "answerable",
        "should_retry",
        "limitation",
        "result_type",
        "repaired",
        "quality_repaired",
        "quality_issue",
        "term_resolution",
        "term_resolution_error",
        "scope",
        "risk_level",
        "assumptions",
        "selected_values",
        "timing",
    ]
    public_payload = {key: payload[key] for key in public_keys if key in payload}

    if "execution" in payload:
        execution = payload.get("execution")
        if isinstance(execution, dict):
            public_payload["execution"] = {
                key: execution[key]
                for key in ("columns", "records", "truncated", "quality_issue")
                if key in execution
            }
        else:
            public_payload["execution"] = execution

    return public_payload


def _public_employee_query_log_payload(value):
    payload = _dump(value)
    if not isinstance(payload, dict):
        return payload

    pagination = payload.get("pagination")
    return {
        key: payload[key]
        for key in ("status", "answerable", "selected_values", "timing")
        if key in payload
    } | {
        "returned_count": pagination.get("returned_count", 0) if isinstance(pagination, dict) else 0,
        "has_more": pagination.get("has_more", False) if isinstance(pagination, dict) else False,
    }


def build_toolkit(engine):
    def prepare_schema(refresh: bool = False):
        return _dump(engine.prepare_schema(refresh=refresh))

    def get_schema(refresh: bool = False):
        return _dump(engine.get_schema(refresh=refresh))

    def generate_cypher(question: str, evidence: str = ""):
        return _dump(engine.generate_cypher(question, evidence=evidence))

    def resolve_terms(question: str, max_candidates: int = 20):
        return _dump(engine.resolve_terms(question, max_candidates=max_candidates))

    def validate_cypher(cypher: str):
        return _dump(engine.validate_cypher(cypher))

    def execute_cypher(cypher: str, max_rows: int = 100):
        return _dump(engine.execute_cypher(cypher, max_rows=max_rows))

    def answer_question(
        question: str,
        evidence: str = "",
        max_rows: int = 100,
        auto_repair: bool = True,
        include_debug: bool = False,
    ):
        result = engine.answer_question(question, evidence=evidence, max_rows=max_rows, auto_repair=auto_repair)
        if include_debug:
            return _dump(result)
        return _public_answer_question_payload(result)

    tools = {
        "prepare_schema": prepare_schema,
        "get_schema": get_schema,
        "resolve_terms": resolve_terms,
        "generate_cypher": generate_cypher,
        "validate_cypher": validate_cypher,
        "execute_cypher": execute_cypher,
        "answer_question": answer_question,
    }

    if getattr(engine, "employee_query_enabled", False):
        def employee_query_failure(*, offset: int, limit: int, limitation: str):
            return {
                "status": "query_failed",
                "answerable": False,
                "scope": {},
                "selected_values": {},
                "employees": [],
                "pagination": EmployeeQueryPagination(
                    offset=max(offset, 0),
                    limit=limit if 1 <= limit <= 50 else 20,
                    returned_count=0,
                    has_more=False,
                ).model_dump(),
                "limitation": limitation,
                "timing": {},
            }

        def query_employees(
            titles: list[str] | None = None,
            departments: list[str] | None = None,
            positions: list[str] | None = None,
            subsidiaries: list[str] | None = None,
            majors: list[str] | None = None,
            projects: list[str] | None = None,
            performance_ratings: list[str] | None = None,
            schools: list[str] | None = None,
            offset: int = 0,
            limit: int = 20,
        ):
            try:
                request = EmployeeQueryRequest(
                    titles=titles or [],
                    departments=departments or [],
                    positions=positions or [],
                    subsidiaries=subsidiaries or [],
                    majors=majors or [],
                    projects=projects or [],
                    performance_ratings=performance_ratings or [],
                    schools=schools or [],
                    offset=offset,
                    limit=limit,
                )
            except ValidationError as exc:
                result = employee_query_failure(
                    offset=offset,
                    limit=limit,
                    limitation=str(exc),
                )
                result["status"] = "invalid_request"
                return result
            try:
                return _dump(engine.query_employees(request))
            except Exception:
                logger.exception("Unexpected employee preset query failure")
                return employee_query_failure(
                    offset=offset,
                    limit=limit,
                    limitation="员工筛选查询执行失败，请稍后重试或联系管理员。",
                )

        tools["query_employees"] = query_employees

    return {
        name: log_mcp_tool_call(
            name,
            tool,
            output_sanitizer=_public_employee_query_log_payload if name == "query_employees" else None,
        )
        for name, tool in tools.items()
    }
