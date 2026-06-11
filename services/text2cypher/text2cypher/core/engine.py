from __future__ import annotations

import logging
import re
import time

from text2cypher.core.employee_query_models import EmployeeQueryRequest, EmployeeQueryResult
from text2cypher.core.employee_query_service import EmployeePresetQueryService
from text2cypher.core.executor import CypherExecutor
from text2cypher.core.generator import CypherGenerator
from text2cypher.core.models import (
    AnswerQuestionResult,
    GenerationResult,
    QueryPlan,
    SchemaResult,
    TermResolutionResult,
    ValidationResult,
)
from text2cypher.core.planner import SinglePassPlanner
from text2cypher.core.result_contracts import normalize_recommendation_execution
from text2cypher.core.result_quality import find_missing_dimension_quality_issue
from text2cypher.core.schema_service import SchemaService
from text2cypher.core.term_resolver import TermResolver
from text2cypher.core.validator import CypherValidator
from text2cypher.core.value_catalog import ValueCatalogService

logger = logging.getLogger(__name__)


class Text2CypherEngine:
    def __init__(
        self,
        *,
        schema_service: SchemaService,
        generator: CypherGenerator,
        validator: CypherValidator,
        executor: CypherExecutor,
        term_resolver: TermResolver | None = None,
        planner: SinglePassPlanner | None = None,
        value_catalog_service: ValueCatalogService | None = None,
        employee_query_service: EmployeePresetQueryService | None = None,
        total_timeout_seconds: float = 30.0,
        clock=time.perf_counter,
    ) -> None:
        self._schema_service = schema_service
        self._generator = generator
        self._validator = validator
        self._executor = executor
        self._term_resolver = term_resolver
        self._planner = planner
        self._value_catalog_service = value_catalog_service
        self._employee_query_service = employee_query_service
        self._total_timeout_seconds = total_timeout_seconds
        self._clock = clock

    @property
    def employee_query_enabled(self) -> bool:
        return self._employee_query_service is not None

    def query_employees(self, request: EmployeeQueryRequest) -> EmployeeQueryResult:
        if self._employee_query_service is None:
            raise RuntimeError("Employee preset query service is not configured")
        return self._employee_query_service.query(request)

    def prepare_schema(self, refresh: bool = False) -> SchemaResult:
        logger.info("prepare_schema(refresh=%s)", refresh)
        result = self._schema_service.prepare_schema(refresh=refresh)
        logger.info("prepare_schema -> refreshed=%s, node_labels=%d, relationship_types=%d",
                     result.refreshed, len(result.node_labels), len(result.relationship_types))
        return result

    def get_schema(self, refresh: bool = False) -> SchemaResult:
        logger.info("get_schema(refresh=%s)", refresh)
        result = self._schema_service.get_schema(refresh=refresh)
        logger.info("get_schema -> schema_text length=%d", len(result.schema_text))
        return result

    def generate_cypher(self, question: str, evidence: str = ""):
        logger.info("generate_cypher(question=%r, evidence=%r)", question, evidence)
        schema = self._schema_service.get_schema()
        result = self._generator.generate(question=question, schema_text=schema.schema_text, evidence=evidence)
        logger.info("generate_cypher -> generated_cypher=%r", result.generated_cypher)
        return result

    def resolve_terms(self, question: str, max_candidates: int = 20) -> TermResolutionResult:
        logger.info("resolve_terms(question=%r, max_candidates=%s)", question, max_candidates)
        schema = self._schema_service.get_schema()
        if self._term_resolver is None:
            logger.info("resolve_terms -> no resolver configured")
            return TermResolutionResult(question=question, normalized_question=question)
        result = self._term_resolver.resolve(question, schema, max_candidates=max_candidates)
        logger.info(
            "resolve_terms -> mappings=%d, unresolved=%d, needs_clarification=%s",
            len(result.mappings),
            len(result.unresolved_terms),
            result.needs_clarification,
        )
        return result

    def validate_cypher(self, cypher: str):
        logger.info("validate_cypher(cypher=%r)", cypher)
        result = self._validator.validate(cypher)
        if result.valid:
            logger.info("validate_cypher -> valid, normalized=%r", result.normalized_cypher)
        else:
            logger.warning("validate_cypher -> INVALID: error=%r, diagnostics=%s",
                           result.error, result.diagnostics)
        return result

    def execute_cypher(self, cypher: str, max_rows: int = 100):
        logger.info("execute_cypher(cypher=%r, max_rows=%s)", cypher, max_rows)
        result = self._executor.execute(cypher, max_rows=max_rows)
        logger.info("execute_cypher -> %d rows, columns=%s, truncated=%s",
                     len(result.records), result.columns, result.truncated)
        if result.quality_issue:
            logger.warning("execute_cypher -> quality_issue=%r", result.quality_issue)
        return result

    def answer_question(
        self,
        question: str,
        evidence: str = "",
        max_rows: int = 100,
        auto_repair: bool = True,
    ) -> AnswerQuestionResult:
        logger.info("answer_question START: question=%r, evidence=%r, max_rows=%s, auto_repair=%s",
                    question, evidence, max_rows, auto_repair)

        if self._planner is not None:
            return self._answer_question_single_pass(
                question=question,
                evidence=evidence,
                max_rows=max_rows,
                auto_repair=auto_repair,
            )

        schema = self._schema_service.get_schema()
        logger.debug("answer_question: schema_text length=%d", len(schema.schema_text))

        effective_question = question
        effective_evidence = evidence
        term_resolution = None
        term_resolution_error = None
        generation = _build_ceramic_research_recommendation_generation(
            question=question,
            schema_text=schema.schema_text,
            evidence=evidence,
        )
        result_type = "recommendation" if generation is not None else "records"
        business_repaired = generation is not None

        if generation is not None:
            logger.info("answer_question: using ceramic research recommendation fast path")
        elif self._term_resolver is not None:
            try:
                term_resolution = self._term_resolver.resolve(question, schema)
                effective_question = term_resolution.normalized_question
                effective_evidence = _append_term_resolution_evidence(evidence, term_resolution)
                logger.info(
                    "answer_question: term resolution mappings=%d, needs_clarification=%s",
                    len(term_resolution.mappings),
                    term_resolution.needs_clarification,
                )
            except Exception as exc:  # pragma: no cover - defensive fallback for live Neo4j issues.
                term_resolution_error = f"{type(exc).__name__}: {exc}"
                logger.warning("answer_question: term resolution failed: %s", term_resolution_error)

        # Phase 1: generate
        if generation is None:
            generation = self._generator.generate(
                question=effective_question,
                schema_text=schema.schema_text,
                evidence=effective_evidence,
            )
            cypher_repair = _repair_business_rule_cypher(effective_question, generation.generated_cypher)
            if cypher_repair is not None:
                repaired_cypher, repair_reason = cypher_repair
                business_repaired = True
                generation = generation.model_copy(
                    update={
                        "generated_cypher": repaired_cypher,
                        "raw_output": f"{generation.raw_output}\n\n[Business rule repair applied: {repair_reason}]",
                    }
                )
        logger.info("answer_question: generated Cypher=%r", generation.generated_cypher)

        validation = self._validator.validate(generation.generated_cypher)
        if validation.valid:
            logger.info("answer_question: validation PASSED, normalized=%r", validation.normalized_cypher)
        else:
            logger.warning("answer_question: validation FAILED: error=%r, diagnostics=%s",
                           validation.error, validation.diagnostics)

        repaired = False
        quality_repaired = False
        quality_issue = None

        # Phase 2: validation repair
        if not validation.valid and auto_repair:
            repaired = True
            repair_evidence = effective_evidence.strip()
            if repair_evidence:
                repair_evidence += "\n\n"
            repair_evidence += f"Validation feedback:\n{validation.error or 'Unknown validation error'}"
            logger.info("answer_question: attempting validation repair with feedback=%r", repair_evidence)

            generation = self._generator.generate(
                question=effective_question,
                schema_text=schema.schema_text,
                evidence=repair_evidence,
            )
            cypher_repair = _repair_business_rule_cypher(effective_question, generation.generated_cypher)
            if cypher_repair is not None:
                repaired_cypher, repair_reason = cypher_repair
                business_repaired = True
                generation = generation.model_copy(
                    update={
                        "generated_cypher": repaired_cypher,
                        "raw_output": f"{generation.raw_output}\n\n[Business rule repair applied: {repair_reason}]",
                    }
                )
            logger.info("answer_question: repair generated Cypher=%r", generation.generated_cypher)

            validation = self._validator.validate(generation.generated_cypher)
            if validation.valid:
                logger.info("answer_question: repair validation PASSED, normalized=%r", validation.normalized_cypher)
            else:
                logger.warning("answer_question: repair validation FAILED: error=%r, diagnostics=%s",
                               validation.error, validation.diagnostics)

        # Phase 3: execute
        execution = None
        if validation.valid:
            execution = self._executor.execute_validated(validation.normalized_cypher, max_rows=max_rows)
            logger.info("answer_question: execution returned %d rows, columns=%s, truncated=%s",
                         len(execution.records), execution.columns, execution.truncated)
            quality_issue = execution.quality_issue or find_missing_dimension_quality_issue(execution)
            if quality_issue:
                logger.warning("answer_question: quality issue detected: %r", quality_issue)

        # Phase 4: quality repair
        if execution is not None and quality_issue and auto_repair:
            quality_repaired = True
            repair_evidence = _append_execution_quality_feedback(
                evidence=effective_evidence,
                cypher=validation.normalized_cypher,
                issue=quality_issue,
            )
            logger.info("answer_question: attempting quality repair with feedback=%r", repair_evidence)

            generation = self._generator.generate(
                question=effective_question,
                schema_text=schema.schema_text,
                evidence=repair_evidence,
            )
            cypher_repair = _repair_business_rule_cypher(effective_question, generation.generated_cypher)
            if cypher_repair is not None:
                repaired_cypher, repair_reason = cypher_repair
                business_repaired = True
                generation = generation.model_copy(
                    update={
                        "generated_cypher": repaired_cypher,
                        "raw_output": f"{generation.raw_output}\n\n[Business rule repair applied: {repair_reason}]",
                    }
                )
            logger.info("answer_question: quality repair generated Cypher=%r", generation.generated_cypher)

            validation = self._validator.validate(generation.generated_cypher)
            if validation.valid:
                logger.info("answer_question: quality repair validation PASSED, normalized=%r", validation.normalized_cypher)
            else:
                logger.warning("answer_question: quality repair validation FAILED: error=%r, diagnostics=%s",
                               validation.error, validation.diagnostics)

            execution = None
            if validation.valid:
                execution = self._executor.execute_validated(validation.normalized_cypher, max_rows=max_rows)
                logger.info("answer_question: quality repair execution returned %d rows, columns=%s",
                             len(execution.records), execution.columns)
                quality_issue = execution.quality_issue or find_missing_dimension_quality_issue(execution) or quality_issue
                if quality_issue:
                    logger.warning("answer_question: quality issue persists after repair: %r", quality_issue)

        result = AnswerQuestionResult(
            generation=generation,
            validation=validation,
            execution=execution,
            result_type=result_type,
            **_derive_answer_contract(
                question=effective_question,
                cypher=validation.normalized_cypher if validation.valid else generation.generated_cypher,
                validation_valid=validation.valid,
                validation_error=validation.error,
                execution=execution,
                quality_issue=quality_issue,
                term_resolution=term_resolution,
            ),
            repaired=business_repaired or repaired or quality_repaired,
            quality_repaired=quality_repaired,
            quality_issue=quality_issue,
            term_resolution=term_resolution,
            term_resolution_error=term_resolution_error,
        )
        logger.info("answer_question DONE: repaired=%s, quality_repaired=%s, quality_issue=%s, execution_rows=%d",
                     result.repaired, result.quality_repaired, result.quality_issue,
                     len(execution.records) if execution else 0)
        return result

    def _answer_question_single_pass(
        self,
        *,
        question: str,
        evidence: str,
        max_rows: int,
        auto_repair: bool,
    ) -> AnswerQuestionResult:
        started_at = self._clock()
        deadline = started_at + self._total_timeout_seconds
        timing: dict[str, float] = {}

        def remaining_seconds() -> float:
            return max(0.0, deadline - self._clock())

        def record_timing(name: str, phase_started_at: float) -> None:
            timing[name] = round((self._clock() - phase_started_at) * 1000, 3)

        try:
            phase_started_at = self._clock()
            schema = self._schema_service.get_schema()
            record_timing("schema_ms", phase_started_at)

            if remaining_seconds() <= 0:
                return _single_pass_failure_result(
                    question=question,
                    schema_text=schema.schema_text,
                    limitation="查询规划超过 30 秒总耗时预算，已停止本次查询。",
                    timing=_finalize_timing(timing, started_at, self._clock),
                )

            phase_started_at = self._clock()
            value_catalog = {}
            if self._value_catalog_service is not None:
                value_catalog = _call_with_optional_timeout(
                    self._value_catalog_service.get_catalog,
                    timeout_seconds=remaining_seconds(),
                    question=question,
                )
            record_timing("catalog_ms", phase_started_at)

            phase_started_at = self._clock()
            plan = self._planner.plan(
                question=question,
                schema_text=schema.schema_text,
                value_catalog=value_catalog,
                evidence=evidence,
                timeout_seconds=remaining_seconds(),
            )
            record_timing("planning_ms", phase_started_at)
        except Exception as exc:
            logger.warning("answer_question single-pass planning failed: %s", exc)
            return _single_pass_failure_result(
                question=question,
                schema_text=getattr(locals().get("schema"), "schema_text", ""),
                limitation=f"查询规划未在可用时间内完成：{exc}",
                timing=_finalize_timing(timing, started_at, self._clock),
            )

        if plan.decision == "clarify":
            return _single_pass_clarification_result(
                question=question,
                schema_text=schema.schema_text,
                plan=plan,
                timing=_finalize_timing(timing, started_at, self._clock),
            )

        generation, business_repaired = _generation_from_query_plan(
            question=question,
            schema_text=schema.schema_text,
            evidence=evidence,
            plan=plan,
        )

        phase_started_at = self._clock()
        validation = _call_with_optional_timeout(
            self._validator.validate,
            generation.generated_cypher,
            timeout_seconds=remaining_seconds(),
        )
        record_timing("validation_ms", phase_started_at)

        repaired = False
        if not validation.valid and auto_repair and remaining_seconds() > 0:
            repaired = True
            phase_started_at = self._clock()
            try:
                plan = self._planner.repair(
                    question=question,
                    schema_text=schema.schema_text,
                    value_catalog=value_catalog,
                    previous_plan=plan,
                    validation_error=validation.error or "Unknown validation error",
                    timeout_seconds=remaining_seconds(),
                )
                record_timing("repair_planning_ms", phase_started_at)
                if plan.decision == "clarify":
                    return _single_pass_clarification_result(
                        question=question,
                        schema_text=schema.schema_text,
                        plan=plan,
                        timing=_finalize_timing(timing, started_at, self._clock),
                    )
                generation, repaired_business_rule = _generation_from_query_plan(
                    question=question,
                    schema_text=schema.schema_text,
                    evidence=evidence,
                    plan=plan,
                )
                business_repaired = business_repaired or repaired_business_rule
                phase_started_at = self._clock()
                validation = _call_with_optional_timeout(
                    self._validator.validate,
                    generation.generated_cypher,
                    timeout_seconds=remaining_seconds(),
                )
                record_timing("repair_validation_ms", phase_started_at)
            except Exception as exc:
                logger.warning("answer_question single-pass repair failed: %s", exc)
                return _single_pass_failure_result(
                    question=question,
                    schema_text=schema.schema_text,
                    limitation=f"查询校验失败，自动修复未在剩余时间内完成：{exc}",
                    timing=_finalize_timing(timing, started_at, self._clock),
                    plan=plan,
                    repaired=True,
                )

        execution = None
        quality_issue = None
        if validation.valid and remaining_seconds() > 0:
            phase_started_at = self._clock()
            try:
                execution = _call_with_optional_timeout(
                    self._executor.execute_validated,
                    validation.normalized_cypher,
                    max_rows=max_rows,
                    timeout_seconds=remaining_seconds(),
                )
            except Exception as exc:
                logger.warning("answer_question single-pass execution failed: %s", exc)
                return _single_pass_failure_result(
                    question=question,
                    schema_text=schema.schema_text,
                    limitation=f"数据库查询未成功执行：{exc}",
                    timing=_finalize_timing(timing, started_at, self._clock),
                    plan=plan,
                    repaired=business_repaired or repaired,
                )
            record_timing("execution_ms", phase_started_at)
            if plan.result_type == "recommendation":
                execution = normalize_recommendation_execution(execution)
            quality_issue = execution.quality_issue or find_missing_dimension_quality_issue(execution)

        result = AnswerQuestionResult(
            generation=generation,
            validation=validation,
            execution=execution,
            result_type=plan.result_type,
            **_derive_answer_contract(
                question=question,
                cypher=validation.normalized_cypher if validation.valid else generation.generated_cypher,
                validation_valid=validation.valid,
                validation_error=validation.error,
                execution=execution,
                quality_issue=quality_issue,
                term_resolution=None,
            ),
            repaired=business_repaired or repaired,
            quality_repaired=False,
            quality_issue=quality_issue,
            scope=plan.scope,
            risk_level=plan.risk_level,
            assumptions=plan.assumptions,
            selected_values=plan.selected_values,
            timing=_finalize_timing(timing, started_at, self._clock),
        )
        logger.info(
            "answer_question single-pass DONE: status=%s, repaired=%s, total_ms=%s",
            result.status,
            result.repaired,
            result.timing.get("total_ms"),
        )
        return result


def _generation_from_query_plan(
    *,
    question: str,
    schema_text: str,
    evidence: str,
    plan: QueryPlan,
) -> tuple[GenerationResult, bool]:
    generated_cypher = plan.cypher
    business_repaired = False
    cypher_repair = _repair_business_rule_cypher(question, generated_cypher)
    if cypher_repair is not None:
        generated_cypher, repair_reason = cypher_repair
        business_repaired = True
        raw_output = f"{plan.raw_output}\n\n[Business rule repair applied: {repair_reason}]"
    else:
        raw_output = plan.raw_output
    return (
        GenerationResult(
            question=question,
            evidence=evidence,
            schema_text=schema_text,
            generated_cypher=generated_cypher,
            raw_output=raw_output,
        ),
        business_repaired,
    )


def _single_pass_clarification_result(
    *,
    question: str,
    schema_text: str,
    plan: QueryPlan,
    timing: dict[str, float],
) -> AnswerQuestionResult:
    limitation = plan.clarification_question or "存在会显著影响查询结论的高风险实体冲突，需要先确认。"
    return AnswerQuestionResult(
        generation=GenerationResult(
            question=question,
            schema_text=schema_text,
            generated_cypher="",
            raw_output=plan.raw_output,
        ),
        validation=ValidationResult(valid=False, normalized_cypher="", error=limitation),
        status="needs_clarification",
        answerable=False,
        should_retry=False,
        limitation=limitation,
        result_type=plan.result_type,
        scope=plan.scope,
        risk_level=plan.risk_level,
        assumptions=plan.assumptions,
        selected_values=plan.selected_values,
        timing=timing,
    )


def _single_pass_failure_result(
    *,
    question: str,
    schema_text: str,
    limitation: str,
    timing: dict[str, float],
    plan: QueryPlan | None = None,
    repaired: bool = False,
) -> AnswerQuestionResult:
    return AnswerQuestionResult(
        generation=GenerationResult(
            question=question,
            schema_text=schema_text,
            generated_cypher=plan.cypher if plan is not None else "",
            raw_output=plan.raw_output if plan is not None else "",
        ),
        validation=ValidationResult(
            valid=False,
            normalized_cypher=plan.cypher if plan is not None else "",
            error=limitation,
        ),
        status="query_failed",
        answerable=False,
        should_retry=False,
        limitation=limitation,
        repaired=repaired,
        result_type=plan.result_type if plan is not None else "records",
        scope=plan.scope if plan is not None else None,
        risk_level=plan.risk_level if plan is not None else None,
        assumptions=plan.assumptions if plan is not None else [],
        selected_values=plan.selected_values if plan is not None else {},
        timing=timing,
    )


def _call_with_optional_timeout(
    method,
    *args,
    timeout_seconds: float,
    **kwargs,
):
    import inspect

    if "timeout_seconds" in inspect.signature(method).parameters:
        kwargs["timeout_seconds"] = max(timeout_seconds, 0.001)
    return method(*args, **kwargs)


def _finalize_timing(
    timing: dict[str, float],
    started_at: float,
    clock,
) -> dict[str, float]:
    return {
        **timing,
        "total_ms": round((clock() - started_at) * 1000, 3),
    }


def _repair_business_rule_cypher(question: str, cypher: str) -> tuple[str, str] | None:
    repaired = _repair_date_now_cypher(cypher)
    if repaired is not None:
        return repaired, "replace Neo4j date now literal"

    repaired = _repair_mid_high_title_org_ranking_cypher(question, cypher)
    if repaired is not None:
        return repaired, "mid-high title organization ranking"

    repaired = _repair_empty_major_cypher(question, cypher)
    if repaired is not None:
        return repaired, "empty major education scope"

    return None


def _repair_date_now_cypher(cypher: str) -> str | None:
    repaired = re.sub(
        r"\bdate\s*\(\s*(['\"])now\1\s*\)",
        "date()",
        cypher or "",
        flags=re.IGNORECASE,
    )
    if repaired == cypher:
        return None
    return repaired


def _build_ceramic_research_recommendation_generation(
    *,
    question: str,
    schema_text: str,
    evidence: str,
) -> GenerationResult | None:
    if not _is_ceramic_research_recommendation_question(question):
        return None

    return GenerationResult(
        question=question,
        evidence=evidence,
        schema_text=schema_text,
        generated_cypher=_ceramic_research_recommendation_cypher(),
        raw_output="Deterministic HR Boss ceramic research recommendation fast path.",
    )


def _is_ceramic_research_recommendation_question(question: str) -> bool:
    normalized = (question or "").casefold()
    recommendation_markers = ("推荐", "候选", "人选", "适合", "人岗匹配", "需要一个", "需要一名", "找出", "查找")
    ceramic_markers = ("瓷粉", "陶瓷", "陶瓷材料", "介电材料", "mlcc", "无机非金属")
    research_markers = ("研发", "材料", "工程师", "经理", "主管")
    return (
        any(marker in normalized for marker in recommendation_markers)
        and any(marker in normalized for marker in ceramic_markers)
        and any(marker in normalized for marker in research_markers)
    )


def _ceramic_research_recommendation_cypher() -> str:
    return """MATCH (e:Employee)
WHERE (
    (e)-[:CURRENTLY_IN_DEPARTMENT]->(:Department)
    OR (e)-[:CURRENTLY_IN_POSITION]->(:Position)
  )
OPTIONAL MATCH (e)-[:HAS_EDUCATION]->(ed:EducationExperience)
WITH e,
  collect(DISTINCT ed.degree) AS degrees,
  collect(DISTINCT ed.school_name) AS schools,
  collect(DISTINCT ed.major) AS majors,
  collect(DISTINCT ed.record_json) AS education_records
OPTIONAL MATCH (e)-[:HAS_WORK_EXPERIENCE]->(we:WorkExperience)
WITH e, degrees, schools, majors, education_records,
  collect(DISTINCT CASE WHEN trim(coalesce(we.role_name, '') + coalesce(we.company_name, '') + coalesce(we.description, '')) = '' THEN NULL ELSE coalesce(we.role_name, '') + ' at ' + coalesce(we.company_name, '') + ' (' + coalesce(we.description, '') + ')' END) AS work_experiences,
  collect(DISTINCT coalesce(we.role_name, '') + ' ' + coalesce(we.company_name, '') + ' ' + coalesce(we.description, '')) AS work_texts
OPTIONAL MATCH (e)-[:HAS_PROJECT_EXPERIENCE]->(pe:ProjectExperience)
WITH e, degrees, schools, majors, education_records, work_experiences, work_texts,
  collect(DISTINCT CASE WHEN trim(coalesce(pe.project_name, '') + coalesce(pe.role_name, '') + coalesce(pe.description, '')) = '' THEN NULL ELSE coalesce(pe.project_name, '') + ' as ' + coalesce(pe.role_name, '') + ' (' + coalesce(pe.description, '') + ')' END) AS project_experiences,
  collect(DISTINCT coalesce(pe.project_name, '') + ' ' + coalesce(pe.role_name, '') + ' ' + coalesce(pe.description, '')) AS project_texts
OPTIONAL MATCH (e)-[:HAS_QUALIFICATION]->(q:Qualification)
WITH e, degrees, schools, majors, education_records, work_experiences, work_texts, project_experiences, project_texts,
  collect(DISTINCT q.qualification_name) AS qualifications,
  collect(DISTINCT coalesce(q.qualification_name, '') + ' ' + coalesce(q.qualification_level, '')) AS qualification_texts
OPTIONAL MATCH (e)-[:HAS_TITLE]->(t:Title)
WITH e, degrees, schools, majors, education_records, work_experiences, work_texts, project_experiences, project_texts, qualifications, qualification_texts,
  collect(DISTINCT t.title_name) AS title_names,
  collect(DISTINCT t.title_level) AS title_levels,
  collect(DISTINCT coalesce(t.title_name, '') + ' ' + coalesce(t.title_level, '')) AS title_texts
WITH e, degrees, schools, majors, work_experiences, project_experiences, qualifications, title_names, title_levels,
  toLower(
    coalesce(e.current_department_name, '') + ' ' +
    coalesce(e.current_position_name, '') + ' ' +
    coalesce(e.current_org_name, '') + ' ' +
    reduce(text = '', item IN majors | text + ' ' + coalesce(item, '')) + ' ' +
    reduce(text = '', item IN education_records | text + ' ' + coalesce(item, '')) + ' ' +
    reduce(text = '', item IN work_texts | text + ' ' + coalesce(item, '')) + ' ' +
    reduce(text = '', item IN project_texts | text + ' ' + coalesce(item, '')) + ' ' +
    reduce(text = '', item IN qualification_texts | text + ' ' + coalesce(item, '')) + ' ' +
    reduce(text = '', item IN title_texts | text + ' ' + coalesce(item, ''))
  ) AS evidence_text
WITH e, degrees, schools, majors, work_experiences, project_experiences, qualifications, title_names, title_levels,
  CASE WHEN evidence_text CONTAINS '瓷粉' THEN 40 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '陶瓷' THEN 25 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '无机非金属' THEN 20 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '介电' THEN 18 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS 'mlcc' THEN 18 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '研发' THEN 15 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '材料' THEN 12 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '工程师' THEN 8 ELSE 0 END +
  CASE WHEN evidence_text CONTAINS '经理' OR evidence_text CONTAINS '主管' THEN 8 ELSE 0 END AS match_score
WHERE match_score > 0
RETURN
  e.employee_id AS employee_id,
  e.employee_name AS employee_name,
  e.current_position_name AS current_position,
  e.current_department_name AS current_department,
  e.current_org_name AS current_org,
  e.tenure_years AS tenure_years,
  degrees,
  schools,
  majors,
  title_names,
  title_levels,
  qualifications,
  [item IN work_experiences WHERE item IS NOT NULL][..5] AS related_work_experiences,
  [item IN project_experiences WHERE item IS NOT NULL][..5] AS related_project_experiences,
  match_score
ORDER BY match_score DESC, e.tenure_years DESC
LIMIT 5"""


def _repair_mid_high_title_org_ranking_cypher(question: str, cypher: str) -> str | None:
    normalized_question = question or ""
    if not any(term in normalized_question for term in ("中高级职称", "中级及以上职称", "中级以上职称")):
        return None
    if not any(term in normalized_question for term in ("子公司", "各公司", "公司", "组织", "单位")):
        return None
    if not any(term in normalized_question for term in ("人数", "排名", "排行", "分布", "统计")):
        return None

    normalized_cypher = (cypher or "").lower()
    if "employee" not in normalized_cypher or "title" not in normalized_cypher:
        return None

    return """MATCH (e:Employee)
WHERE (
    (e)-[:CURRENTLY_IN_DEPARTMENT]->(:Department)
    OR (e)-[:CURRENTLY_IN_POSITION]->(:Position)
  )
  AND e.current_org_name IS NOT NULL
  AND e.current_org_name <> ''
  AND e.current_org_name <> '未填写'
  AND e.current_org_name <> '未知'
  AND e.current_org_name <> '无'
  AND e.current_org_name <> 'N/A'
WITH e
MATCH (e)-[:HAS_TITLE]->(t:Title)
WHERE t.title_level IN ['中级', '副高级', '正高级']
RETURN e.current_org_name AS org_name, count(DISTINCT e) AS employee_count
ORDER BY employee_count DESC"""


def _repair_empty_major_cypher(question: str, cypher: str) -> str | None:
    normalized_question = question or ""
    if "专业" not in normalized_question:
        return None
    if not any(term in normalized_question for term in ("为空", "空", "无", "未填写")):
        return None

    normalized_cypher = (cypher or "").lower()
    if "employee" not in normalized_cypher:
        return None
    if "major" not in normalized_cypher and "专业" not in cypher:
        return None

    return """MATCH (e:Employee)-[:HAS_EDUCATION]->(ed:EducationExperience)
WHERE (
    (e)-[:CURRENTLY_IN_DEPARTMENT]->(:Department)
    OR (e)-[:CURRENTLY_IN_POSITION]->(:Position)
  )
  AND (
    ed.major IS NULL
    OR trim(toString(ed.major)) = ''
    OR ed.major = '无'
  )
RETURN count(DISTINCT e) AS employee_count"""


def _derive_answer_contract(
    *,
    question: str,
    cypher: str,
    validation_valid: bool,
    validation_error: str | None,
    execution,
    quality_issue: str | None,
    term_resolution: TermResolutionResult | None,
) -> dict[str, object]:
    if term_resolution is not None:
        if term_resolution.needs_clarification:
            return {
                "status": "needs_clarification",
                "answerable": False,
                "should_retry": False,
                "limitation": term_resolution.clarification_question or "字段值存在歧义，需要用户确认口径后再查询。",
            }
        unresolved_terms = [
            term
            for term in term_resolution.unresolved_terms
            if not _unresolved_term_is_explained_by_cypher(term=term, cypher=cypher)
        ]
        if unresolved_terms:
            terms = "、".join(unresolved_terms)
            return {
                "status": "needs_clarification",
                "answerable": False,
                "should_retry": False,
                "limitation": f"术语“{terms}”没有匹配到明确的图谱字段值或业务定义，需要先确认筛选口径。",
            }

    if not validation_valid:
        return {
            "status": "query_failed",
            "answerable": False,
            "should_retry": False,
            "limitation": validation_error or "生成的 Cypher 未通过校验，已完成自动修复尝试但仍无法可靠查询。",
        }

    if _requires_causal_employment_evidence(question) and not _cypher_checks_causal_employment_reason(cypher):
        return {
            "status": "no_reliable_evidence",
            "answerable": False,
            "should_retry": False,
            "limitation": (
                "当前图谱查询只能识别绩效记录或雇佣变动记录，不能证明某次辞退、降职或离职是因为绩效不达标/"
                "工作表现不佳导致；需要明确的变动原因字段证据后才能给出名单。"
            ),
        }

    if execution is None:
        return {
            "status": "query_failed",
            "answerable": False,
            "should_retry": False,
            "limitation": "查询未执行成功，无法形成可靠结果。",
        }

    if quality_issue:
        return {
            "status": "query_failed",
            "answerable": False,
            "should_retry": False,
            "limitation": f"查询结果存在质量问题：{quality_issue}",
        }

    return {"status": "success", "answerable": True, "should_retry": False, "limitation": None}


def _unresolved_term_is_explained_by_cypher(*, term: str, cypher: str) -> bool:
    normalized_term = (term or "").strip().lower()
    normalized_cypher = (cypher or "").lower()
    if not normalized_term or not normalized_cypher:
        return False

    school_level_terms = {
        "985": ("985",),
        "211": ("211",),
        "985/211": ("985", "211"),
    }
    if normalized_term in school_level_terms:
        tokens = school_level_terms[normalized_term]
        return _cypher_uses_education_experience_school_type(normalized_cypher) and any(token in normalized_cypher for token in tokens)

    organization_dimension_terms = {
        "子公司",
        "各子公司",
        "公司",
        "各公司",
        "组织",
        "各组织",
        "单位",
        "各单位",
    }
    if normalized_term in organization_dimension_terms:
        return _cypher_uses_organization_dimension(normalized_cypher)

    mid_or_above_title_terms = {
        "中高级职称",
        "中级及以上职称",
        "中级以上职称",
    }
    if normalized_term in mid_or_above_title_terms:
        return _cypher_uses_mid_or_above_title_level(normalized_cypher)

    return False


def _cypher_uses_education_experience_school_type(normalized_cypher: str) -> bool:
    aliases = set(re.findall(r"\(\s*([a-z_][a-z0-9_]*)\s*:\s*`?educationexperience`?", normalized_cypher))
    return any(re.search(rf"\b{re.escape(alias)}\s*\.\s*school_type\b", normalized_cypher) for alias in aliases)


def _cypher_uses_organization_dimension(normalized_cypher: str) -> bool:
    if "current_org_name" in normalized_cypher:
        return True
    if "belongs_to_organization" in normalized_cypher:
        return True

    organization_aliases = set(re.findall(r"\(\s*([a-z_][a-z0-9_]*)\s*:\s*`?organization`?", normalized_cypher))
    return any(re.search(rf"\b{re.escape(alias)}\s*\.\s*org_name\b", normalized_cypher) for alias in organization_aliases)


def _cypher_uses_mid_or_above_title_level(normalized_cypher: str) -> bool:
    return (
        "title_level" in normalized_cypher
        and "中级" in normalized_cypher
        and "副高级" in normalized_cypher
        and "正高级" in normalized_cypher
    )


def _requires_causal_employment_evidence(question: str) -> bool:
    question = question or ""
    action_markers = ("辞退", "降职", "离职", "开除", "淘汰")
    cause_markers = ("因为", "由于", "因", "导致", "原因", "表现不佳", "绩效不达标", "不达标", "工作表现")
    return any(marker in question for marker in action_markers) and any(marker in question for marker in cause_markers)


def _cypher_checks_causal_employment_reason(cypher: str) -> bool:
    normalized = (cypher or "").lower()
    reason_fields = ("change_reason", "record_json", "变动原因")
    reason_values = ("绩效", "表现", "不达标", "不合格", "待提升", "淘汰")
    return any(field.lower() in normalized for field in reason_fields) and any(value in normalized for value in reason_values)


def _append_execution_quality_feedback(*, evidence: str, cypher: str, issue: str) -> str:
    feedback = (
        "Execution feedback:\n"
        f"{issue}\n\n"
        "Previous Cypher:\n"
        f"{cypher}\n\n"
        "Repair requirement:\n"
        "The previous Cypher executed successfully, but the answer contains invalid missing ranking/grouping "
        "dimension values. Regenerate the Cypher. Filter the grouping dimension before COUNT, ORDER BY, or LIMIT, "
        'using conditions such as `field IS NOT NULL` and `trim(toString(field)) <> ""`; also exclude explicit '
        "not-filled values such as `未填写` when appropriate."
    )

    existing = evidence.strip()
    if existing:
        return f"{existing}\n\n{feedback}"
    return feedback


def _append_term_resolution_evidence(evidence: str, term_resolution: TermResolutionResult) -> str:
    lines: list[str] = []
    for mapping in term_resolution.mappings:
        if mapping.status == "resolved" and mapping.matched_value:
            lines.append(
                f'- User term "{mapping.source}" maps to {mapping.label}.{mapping.property} = '
                f'"{mapping.matched_value}" with confidence {mapping.confidence:.2f}.'
            )
        elif mapping.status == "ambiguous":
            values = ", ".join(f'"{candidate.value}"' for candidate in mapping.candidates)
            lines.append(f'- User term "{mapping.source}" is ambiguous for {mapping.label}.{mapping.property}.')
            if values:
                lines.append(f"- Candidates: {values}.")
            lines.append("- Do not assume one candidate without clarification.")
        elif mapping.status == "unresolved":
            lines.append(f'- User term "{mapping.source}" did not match a whitelisted canonical field value.')

    if any(mapping.status == "resolved" for mapping in term_resolution.mappings):
        lines.append("- Use the mapped canonical value in Cypher literals.")

    if not lines:
        return evidence

    block = "Term resolution:\n" + "\n".join(lines)
    existing = evidence.strip()
    if existing:
        return f"{existing}\n\n{block}"
    return block
