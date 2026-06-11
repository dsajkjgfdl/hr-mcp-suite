from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from llama_index.core.prompts import PromptTemplate
from llama_index.llms.openai_like import OpenAILike

from text2cypher.config import AppSettings
from text2cypher.core.models import QueryPlan
from text2cypher.core.prompt_context import compact_profile_text, compact_schema_text


PLANNER_INSTRUCTIONS = """
You are the single-pass query planner for an HR leadership assistant.
Return one JSON object only. Do not use Markdown.

The JSON fields are:
- decision: "query" or "clarify"
- result_type: "records" or "recommendation"
- risk_level: "low", "medium", or "high"
- scope: concise Chinese description of the applied employee/organization scope
- assumptions: array of concise Chinese explanations of defaults or merged business scope
- selected_values: object mapping graph fields to arrays of selected canonical values; always use arrays
- cypher: one read-only Cypher query, or an empty string when decision is "clarify"
- clarification_question: one concise Chinese question, or null

Decision policy:
- If the user did not specify an organization scope, 默认按全集团当前员工统计.
- Reuse an explicit conversation scope when it is supplied in additional evidence.
- For job families, related departments, related positions, synonyms, and fuzzy business expressions,
  合并所有高相关候选 and query directly. Explain the applied scope in assumptions.
- Use reasonable leadership defaults for medium-risk ambiguity and query directly.
- Clarify only for high-risk conflicts: conflicting specific-person identities, clearly different business
  entities, or choices likely to reverse the conclusion or materially change the result.
- Never clarify merely because several related candidate values exist.
- Use only values from the value catalog when exact canonical values are needed.
- For broad job families or fuzzy categories, you may generate semantic CONTAINS keywords even when no
  exact canonical candidate appears in the compact value catalog.
- For person recommendation, candidate selection, or person-job matching questions, set
  result_type="recommendation". The Cypher RETURN clause must expose this stable recommendation schema:
  employee_id, employee_name, current_position, current_department, current_org, tenure_years,
  degrees, schools, majors, title_names, related_project_experiences. Use these exact aliases.
  employee_name is required. Return the other aliases even when their values are null or empty lists.
- For all other questions, set result_type="records".
- Use Neo4j `date()` for the current date. Never generate `date("now")` or `date('now')`.
- Generate read-only Cypher using only the supplied schema and business profile.
""".strip()


REPAIR_INSTRUCTIONS = """
Repair the previous single-pass query plan after local Cypher validation failed.
Return the same JSON shape as the original plan and preserve its result_type, scope, assumptions, selected
values, and recommendation result aliases unless the validation error requires changing them. Fix only the
Cypher validation problem.
Return one JSON object only. Do not use Markdown.
""".strip()


class SinglePassPlanner:
    def __init__(self, settings: AppSettings, llm_cls: type = OpenAILike) -> None:
        self._settings = settings
        self._llm_cls = llm_cls

    def _build_llm(self, timeout_seconds: float):
        additional_kwargs = {"response_format": {"type": "json_object"}}
        base_url = self._settings.llm.base_url
        if (
            not self._settings.llm.thinking_enabled
            and base_url
            and urlparse(base_url).hostname == "api.deepseek.com"
        ):
            additional_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

        return self._llm_cls(
            model=self._settings.llm.model,
            api_key=self._settings.llm.api_key,
            api_base=self._settings.llm.base_url,
            temperature=self._settings.llm.temperature,
            max_tokens=self._settings.llm.max_tokens,
            timeout=min(timeout_seconds, self._settings.llm.timeout_seconds),
            max_retries=self._settings.llm.max_retries,
            additional_kwargs=additional_kwargs,
            is_chat_model=True,
        )

    def plan(
        self,
        *,
        question: str,
        schema_text: str,
        value_catalog: dict[str, list[str]],
        evidence: str = "",
        timeout_seconds: float,
    ) -> QueryPlan:
        prompt = PromptTemplate(
            "{instructions}\n\n"
            "Business profile:\n{profile}\n\n"
            "Graph schema:\n{schema}\n\n"
            "Canonical value catalog:\n{value_catalog}\n\n"
            "Additional evidence / conversation scope:\n{evidence}\n\n"
            "User question:\n{question}"
        )
        raw_output = str(
            self._build_llm(timeout_seconds).predict(
                prompt,
                instructions=PLANNER_INSTRUCTIONS,
                profile=compact_profile_text(self._settings.profile.content),
                schema=compact_schema_text(schema_text),
                value_catalog=json.dumps(value_catalog, ensure_ascii=False),
                evidence=evidence,
                question=question,
            )
        )
        return _parse_query_plan(raw_output)

    def repair(
        self,
        *,
        question: str,
        schema_text: str,
        value_catalog: dict[str, list[str]],
        previous_plan: QueryPlan,
        validation_error: str,
        timeout_seconds: float,
    ) -> QueryPlan:
        prompt = PromptTemplate(
            "{instructions}\n\n"
            "Business profile:\n{profile}\n\n"
            "Graph schema:\n{schema}\n\n"
            "Canonical value catalog:\n{value_catalog}\n\n"
            "User question:\n{question}\n\n"
            "Previous plan:\n{previous_plan}\n\n"
            "Validation error:\n{validation_error}"
        )
        raw_output = str(
            self._build_llm(timeout_seconds).predict(
                prompt,
                instructions=REPAIR_INSTRUCTIONS,
                profile=compact_profile_text(self._settings.profile.content),
                schema=compact_schema_text(schema_text),
                value_catalog=json.dumps(value_catalog, ensure_ascii=False),
                question=question,
                previous_plan=previous_plan.model_dump_json(),
                validation_error=validation_error,
            )
        )
        return _parse_query_plan(raw_output)


def _parse_query_plan(raw_output: str) -> QueryPlan:
    text = raw_output.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]

    payload = _normalize_plan_payload(json.loads(text))
    plan = QueryPlan.model_validate(payload)
    if plan.decision == "query" and not plan.cypher.strip():
        raise ValueError("Single-pass planner returned decision=query without Cypher")
    if plan.decision == "clarify" and plan.risk_level != "high":
        raise ValueError("Single-pass planner may clarify only for high-risk conflicts")
    return plan.model_copy(update={"raw_output": raw_output})


def _normalize_plan_payload(payload: dict) -> dict:
    normalized = dict(payload)

    assumptions = normalized.get("assumptions")
    if isinstance(assumptions, str):
        normalized["assumptions"] = [assumptions] if assumptions.strip() else []
    elif assumptions is None:
        normalized["assumptions"] = []

    selected_values = normalized.get("selected_values")
    if not isinstance(selected_values, dict):
        normalized["selected_values"] = {}
    else:
        normalized["selected_values"] = {
            str(field): [str(values)] if isinstance(values, str) else values
            for field, values in selected_values.items()
        }

    return normalized
