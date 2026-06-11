from __future__ import annotations

import logging
import re

from neo4j import GraphDatabase, Query

from text2cypher.config import AppSettings
from text2cypher.core.cypher import contains_prohibited_clause, find_unquoted_fullwidth_punctuation, normalize_cypher
from text2cypher.core.models import ValidationResult

logger = logging.getLogger(__name__)

_EMPLOYEE_NAME_LITERAL_PATTERNS = (
    re.compile(r'\bemployee_name\s*:\s*"(?P<value>(?:\\.|[^"\\])*)"', re.IGNORECASE),
    re.compile(r"\bemployee_name\s*:\s*'(?P<value>(?:\\.|[^'\\])*)'", re.IGNORECASE),
    re.compile(r'\bemployee_name\s*=\s*"(?P<value>(?:\\.|[^"\\])*)"', re.IGNORECASE),
    re.compile(r"\bemployee_name\s*=\s*'(?P<value>(?:\\.|[^'\\])*)'", re.IGNORECASE),
)
_EMPLOYEE_NAME_CONTAINS_LITERAL_PATTERNS = (
    re.compile(
        r'(?P<prefix>\b(?:[A-Za-z_][A-Za-z0-9_]*\.)?employee_name\s*)CONTAINS\s*(?P<quote>")(?P<value>(?:\\.|[^"\\])*)"',
        re.IGNORECASE,
    ),
    re.compile(
        r"(?P<prefix>\b(?:[A-Za-z_][A-Za-z0-9_]*\.)?employee_name\s*)CONTAINS\s*(?P<quote>')(?P<value>(?:\\.|[^'\\])*)'",
        re.IGNORECASE,
    ),
)
_CJK_NAME_NUMERIC_SUFFIX_SPACING_PATTERN = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=\d)")
_DATE_NOW_LITERAL_PATTERN = re.compile(r"\bdate\s*\(\s*(?P<quote>['\"])now(?P=quote)\s*\)", re.IGNORECASE)
_CLAUSE_BOUNDARY_PATTERN = re.compile(
    r"\b(?:OPTIONAL\s+MATCH|MATCH|WITH|RETURN|ORDER\s+BY|SKIP|LIMIT|UNWIND|CALL)\b",
    re.IGNORECASE,
)
_WHERE_PATTERN = re.compile(r"\bWHERE\b", re.IGNORECASE)
_KNOWN_NODE_PROPERTIES: dict[str, set[str]] = {
    "Contract": {
        "contract_key",
        "contract_number",
        "contract_status",
        "contract_term",
        "contract_type_name",
        "employee_id",
        "end_date",
        "end_month",
        "end_year",
        "party_a_name",
        "record_json",
        "run_id",
        "start_date",
        "start_month",
        "start_year",
    },
    "ContractType": {"contract_type_name"},
    "Department": {"department_key", "department_name", "org_name", "run_id"},
    "EducationExperience": {
        "degree",
        "degree_mode",
        "education_key",
        "employee_id",
        "end_date",
        "end_month",
        "end_year",
        "is_highest_degree",
        "major",
        "record_json",
        "run_id",
        "school_name",
        "school_type",
        "start_date",
        "start_month",
        "start_year",
        "study_mode",
    },
    "Employee": {
        "age",
        "age_band",
        "birth_date",
        "birth_month",
        "birth_year",
        "confidential_flag",
        "current_center_name",
        "current_department_name",
        "current_org_name",
        "current_org_unit_name",
        "current_org_unit_path",
        "current_position_name",
        "employee_id",
        "employee_name",
        "ethnicity",
        "gender",
        "hire_date",
        "hire_month",
        "hire_year",
        "marital_status",
        "native_place",
        "political_status",
        "run_id",
        "tenure_years",
    },
    "EmploymentChange": {
        "change_key",
        "change_reason",
        "change_type",
        "department_name",
        "employee_id",
        "employment_status",
        "end_date",
        "end_month",
        "end_year",
        "position_name",
        "record_json",
        "run_id",
        "start_date",
        "start_month",
        "start_year",
    },
    "HonorReward": {
        "content",
        "employee_id",
        "honor_reward_key",
        "honor_type_name",
        "occurred_at",
        "occurred_month",
        "occurred_year",
        "record_json",
        "run_id",
    },
    "HonorType": {"honor_type_name"},
    "Organization": {"org_name", "run_id"},
    "OrgUnit": {"center_name", "full_path", "org_name", "org_unit_name"},
    "PerformanceAssessment": {
        "assessment_result",
        "assessment_year",
        "assessment_year_int",
        "employee_id",
        "manager_score",
        "performance_key",
        "record_json",
        "run_id",
    },
    "Position": {"org_name", "position_key", "position_name", "run_id"},
    "ProjectExperience": {
        "description",
        "employee_id",
        "end_date",
        "end_month",
        "end_year",
        "project_key",
        "project_name",
        "record_json",
        "role_name",
        "run_id",
        "start_date",
        "start_month",
        "start_year",
    },
    "Qualification": {
        "employee_id",
        "issued_at",
        "issued_month",
        "issued_year",
        "issuer_name",
        "qualification_key",
        "qualification_level",
        "qualification_name",
        "qualification_type_name",
        "record_json",
        "run_id",
    },
    "QualificationType": {"qualification_type_name"},
    "School": {"school_name", "school_type"},
    "SocialRelation": {
        "company_name",
        "employee_id",
        "name",
        "phone_number",
        "record_json",
        "relationship_to_employee",
        "run_id",
        "social_relation_key",
    },
    "Title": {"employee_id", "record_json", "run_id", "title_key", "title_level", "title_name"},
    "WorkExperience": {
        "company_name",
        "description",
        "employee_id",
        "end_date",
        "end_month",
        "end_year",
        "experience_type",
        "record_json",
        "role_name",
        "run_id",
        "start_date",
        "start_month",
        "start_year",
        "work_experience_key",
    },
}
_NODE_ALIAS_PATTERN = re.compile(
    r"\(\s*(?P<alias>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*`?(?P<label>[A-Za-z][A-Za-z0-9_]*)`?",
)
_PROPERTY_ACCESS_PATTERN = re.compile(
    r"\b(?P<alias>[A-Za-z_][A-Za-z0-9_]*)\s*\.\s*`?(?P<property>[A-Za-z_][A-Za-z0-9_]*)`?"
)


class CypherValidator:
    def __init__(self, settings: AppSettings, driver_factory=GraphDatabase.driver) -> None:
        self._settings = settings
        self._driver_factory = driver_factory

    def validate(
        self,
        cypher: str,
        timeout_seconds: float | None = None,
        parameters: dict[str, object] | None = None,
    ) -> ValidationResult:
        normalized = normalize_cypher(cypher)
        logger.debug("validate: input=%r, normalized=%r", cypher, normalized)

        punctuation = find_unquoted_fullwidth_punctuation(normalized)
        if punctuation:
            token, replacement, offset = punctuation
            logger.warning("validate -> REJECTED: full-width punctuation %r at offset %d", token, offset)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=(
                    f"Detected full-width Chinese punctuation / 全角中文标点 `{token}` outside a string literal at offset {offset}. "
                    f"Replace it with ASCII `{replacement}` and call validate_cypher again before executing."
                ),
                diagnostics={
                    "phase": "preflight",
                    "invalid_token": token,
                    "replacement": replacement,
                    "offset": offset,
                },
            )
        prohibited = contains_prohibited_clause(normalized)
        procedure_call = _contains_procedure_call(normalized)
        if prohibited or procedure_call:
            token = prohibited or "CALL"
            logger.warning("validate -> REJECTED: prohibited clause %r", token)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=f"Rejected non-read-only Cypher containing `{token}`",
                diagnostics={"prohibited_clause": token},
            )

        date_now = _find_date_now_literal(normalized)
        if date_now is not None:
            logger.warning("validate -> REJECTED: invalid date now literal %r", date_now)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=(
                    f"Invalid current-date expression `{date_now}`. Neo4j cannot parse `now` as a Date text. "
                    "Use `date()` for the current date instead."
                ),
                diagnostics={
                    "phase": "preflight",
                    "reason": "invalid_date_now_literal",
                    "invalid_expression": date_now,
                    "replacement": "date()",
                },
            )

        normalized = _normalize_employee_name_contains_spaced_numeric_suffix(normalized)

        invalid_employee_name = _find_employee_name_literal_with_whitespace(normalized)
        if invalid_employee_name is not None:
            logger.warning("validate -> REJECTED: employee_name whitespace in %r", invalid_employee_name)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=(
                    "Invalid employee_name literal: employee/person names must not contain whitespace. "
                    f"Use the exact user-provided name without inserted spaces; got `{invalid_employee_name}`."
                ),
                diagnostics={
                    "phase": "preflight",
                    "property": "employee_name",
                    "invalid_value": invalid_employee_name,
                    "reason": "employee_name_whitespace",
                },
            )

        ungrouped_current_employee_or = _find_ungrouped_current_employee_or(normalized)
        if ungrouped_current_employee_or is not None:
            logger.warning("validate -> REJECTED: ungrouped current employee OR condition")
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=(
                    "Current employee scope combines `CURRENTLY_IN_DEPARTMENT` and `CURRENTLY_IN_POSITION` with "
                    "a top-level OR in a WHERE clause that also has top-level AND filters. Wrap the OR scope in "
                    "parentheses before adding other filters, for example: `WHERE ((e)-[:CURRENTLY_IN_DEPARTMENT]->"
                    "(:Department) OR (e)-[:CURRENTLY_IN_POSITION]->(:Position)) AND ...`."
                ),
                diagnostics={
                    "phase": "preflight",
                    "reason": "ungrouped_current_employee_or",
                    "where_clause": ungrouped_current_employee_or,
                },
            )

        unknown_property = _find_unknown_property_for_labeled_alias(normalized)
        if unknown_property is not None:
            alias, label, property_name = unknown_property
            logger.warning("validate -> REJECTED: unknown property %s.%s", label, property_name)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=(
                    f"Unknown property `{label}.{property_name}` for alias `{alias}`. "
                    "Use a property declared on that node label in the graph schema."
                ),
                diagnostics={
                    "phase": "preflight",
                    "reason": "unknown_property",
                    "alias": alias,
                    "label": label,
                    "property": property_name,
                },
            )

        driver = self._driver_factory(
            self._settings.neo4j.uri,
            auth=(self._settings.neo4j.username, self._settings.neo4j.password),
        )
        try:
            timeout = self._settings.neo4j.timeout_seconds
            if timeout_seconds is not None:
                timeout = min(timeout, max(timeout_seconds, 0.001))
            with driver.session(database=self._settings.neo4j.database) as session:
                query = Query(f"EXPLAIN {normalized}", timeout=timeout)
                if parameters:
                    session.run(query, parameters).consume()
                else:
                    session.run(query).consume()
            logger.debug("validate -> PASSED: EXPLAIN succeeded")
            return ValidationResult(valid=True, normalized_cypher=normalized)
        except Exception as exc:
            logger.warning("validate -> REJECTED: EXPLAIN failed: %s", exc)
            return ValidationResult(
                valid=False,
                normalized_cypher=normalized,
                error=str(exc),
                diagnostics={"phase": "explain"},
            )
        finally:
            driver.close()


def _contains_procedure_call(cypher: str) -> bool:
    upper = cypher.upper()
    for match in re.finditer(r"\bCALL\b", upper):
        tail = upper[match.end():].lstrip()
        if not tail.startswith("{"):
            return True
    return False


def _find_date_now_literal(cypher: str) -> str | None:
    for match in _DATE_NOW_LITERAL_PATTERN.finditer(cypher):
        if not _is_inside_quoted_literal(cypher, match.start()):
            return match.group(0)
    return None


def _find_employee_name_literal_with_whitespace(cypher: str) -> str | None:
    for pattern in _EMPLOYEE_NAME_LITERAL_PATTERNS:
        for match in pattern.finditer(cypher):
            value = match.group("value")
            if any(char.isspace() for char in value):
                return value
    return None


def _normalize_employee_name_contains_spaced_numeric_suffix(cypher: str) -> str:
    normalized = cypher
    for pattern in _EMPLOYEE_NAME_CONTAINS_LITERAL_PATTERNS:
        def replace(match: re.Match[str]) -> str:
            value = match.group("value")
            compacted = _CJK_NAME_NUMERIC_SUFFIX_SPACING_PATTERN.sub("", value)
            if compacted == value:
                return match.group(0)
            quote = match.group("quote")
            return f"{match.group('prefix')}= {quote}{compacted}{quote}"

        normalized = pattern.sub(replace, normalized)
    return normalized


def _find_ungrouped_current_employee_or(cypher: str) -> str | None:
    for where_clause in _where_clause_bodies(cypher):
        upper_clause = where_clause.upper()
        if "CURRENTLY_IN_DEPARTMENT" not in upper_clause or "CURRENTLY_IN_POSITION" not in upper_clause:
            continue

        operators = _top_level_boolean_operators(where_clause)
        if not any(operator == "AND" for operator, _position in operators):
            continue

        for operator, position in operators:
            if operator != "OR":
                continue
            left = where_clause[:position].upper()
            right = where_clause[position + len(operator):].upper()
            if (
                ("CURRENTLY_IN_DEPARTMENT" in left and "CURRENTLY_IN_POSITION" in right)
                or ("CURRENTLY_IN_POSITION" in left and "CURRENTLY_IN_DEPARTMENT" in right)
            ):
                return where_clause.strip()

    return None


def _find_unknown_property_for_labeled_alias(cypher: str) -> tuple[str, str, str] | None:
    alias_labels: dict[str, str] = {}
    for match in _NODE_ALIAS_PATTERN.finditer(cypher):
        if _is_inside_quoted_literal(cypher, match.start()):
            continue
        label = match.group("label")
        if label in _KNOWN_NODE_PROPERTIES:
            alias_labels[match.group("alias")] = label

    if not alias_labels:
        return None

    for match in _PROPERTY_ACCESS_PATTERN.finditer(cypher):
        if _is_inside_quoted_literal(cypher, match.start()):
            continue
        alias = match.group("alias")
        label = alias_labels.get(alias)
        if label is None:
            continue
        property_name = match.group("property")
        if property_name not in _KNOWN_NODE_PROPERTIES[label]:
            return alias, label, property_name

    return None


def _where_clause_bodies(cypher: str) -> list[str]:
    bodies = []
    for match in _WHERE_PATTERN.finditer(cypher):
        if _is_inside_quoted_literal(cypher, match.start()):
            continue
        start = match.end()
        end = len(cypher)
        for boundary in _CLAUSE_BOUNDARY_PATTERN.finditer(cypher, start):
            if not _is_inside_quoted_literal(cypher, boundary.start()):
                end = boundary.start()
                break
        bodies.append(cypher[start:end])
    return bodies


def _top_level_boolean_operators(text: str) -> list[tuple[str, int]]:
    operators = []
    in_single = False
    in_double = False
    in_backtick = False
    escaped = False
    paren_depth = 0
    bracket_depth = 0
    brace_depth = 0
    index = 0

    while index < len(text):
        char = text[index]
        if escaped:
            escaped = False
            index += 1
            continue
        if char == "\\" and (in_single or in_double):
            escaped = True
            index += 1
            continue
        if char == "'" and not in_double and not in_backtick:
            in_single = not in_single
            index += 1
            continue
        if char == '"' and not in_single and not in_backtick:
            in_double = not in_double
            index += 1
            continue
        if char == "`" and not in_single and not in_double:
            in_backtick = not in_backtick
            index += 1
            continue
        if in_single or in_double or in_backtick:
            index += 1
            continue

        if char == "(":
            paren_depth += 1
        elif char == ")" and paren_depth > 0:
            paren_depth -= 1
        elif char == "[":
            bracket_depth += 1
        elif char == "]" and bracket_depth > 0:
            bracket_depth -= 1
        elif char == "{":
            brace_depth += 1
        elif char == "}" and brace_depth > 0:
            brace_depth -= 1

        if paren_depth == 0 and bracket_depth == 0 and brace_depth == 0:
            match = re.match(r"\b(AND|OR)\b", text[index:], re.IGNORECASE)
            if match:
                operators.append((match.group(1).upper(), index))
                index += len(match.group(1))
                continue

        index += 1

    return operators


def _is_inside_quoted_literal(text: str, offset: int) -> bool:
    in_single = False
    in_double = False
    in_backtick = False
    escaped = False

    for char in text[:offset]:
        if escaped:
            escaped = False
            continue
        if char == "\\" and (in_single or in_double):
            escaped = True
            continue
        if char == "'" and not in_double and not in_backtick:
            in_single = not in_single
            continue
        if char == '"' and not in_single and not in_backtick:
            in_double = not in_double
            continue
        if char == "`" and not in_single and not in_double:
            in_backtick = not in_backtick

    return in_single or in_double or in_backtick
