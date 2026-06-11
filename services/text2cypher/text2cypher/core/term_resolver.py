from __future__ import annotations

import logging
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable

from neo4j import GraphDatabase, Query

from text2cypher.config import AppSettings
from text2cypher.core.business_aliases import term_alias
from text2cypher.core.term_extractor import ExtractedMention, LLMTermExtractor, TermExtractionResult
from text2cypher.core.models import SchemaResult, TermCandidate, TermMapping, TermResolutionResult

logger = logging.getLogger(__name__)

ValueProvider = Callable[..., list[str]]

INVALID_VALUES = {"未填写", "未知", "无", "N/A", "n/a"}
RESOLVE_THRESHOLD = 0.85
RESOLVE_MARGIN = 0.10
AMBIGUOUS_THRESHOLD = 0.65


@dataclass(frozen=True)
class FieldSpec:
    label: str
    property: str


WHITELIST = (
    FieldSpec("Organization", "org_name"),
    FieldSpec("Department", "department_name"),
    FieldSpec("OrgUnit", "org_unit_name"),
    FieldSpec("Position", "position_name"),
    FieldSpec("Title", "title_name"),
)

class TermResolver:
    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        driver_factory=GraphDatabase.driver,
        value_provider: ValueProvider | None = None,
        extractor: object | None = None,
    ) -> None:
        self._settings = settings
        self._driver_factory = driver_factory
        self._value_provider = value_provider
        if extractor is not None:
            self._extractor = extractor
        else:
            if settings is None:
                raise ValueError("settings is required when extractor is not provided")
            self._extractor = LLMTermExtractor(settings)

    def resolve(self, question: str, schema: SchemaResult, max_candidates: int = 20) -> TermResolutionResult:
        extraction = self._extractor.extract(question)
        mentions = _mentions_from_extraction(extraction, question)
        if not mentions:
            return TermResolutionResult(question=question, normalized_question=question)

        fields = list(_schema_whitelist_fields(schema))
        mappings: list[TermMapping] = []
        unresolved_terms: list[str] = []
        needs_clarification = False
        clarification_question = None
        normalized_question = question
        resolved_by_source: dict[str, TermMapping] = {}

        for mention in mentions:
            source = mention.text.strip()
            label, search_terms, score_terms, hint_terms = _term_details_from_mention(mention)
            context = _context_for_source(source, extraction, resolved_by_source)
            candidates = self._candidates_for_term(
                label=label,
                search_terms=list(search_terms),
                score_terms=score_terms,
                hint_terms=hint_terms,
                fields=fields,
                max_candidates=max_candidates,
                context=context,
            )
            mapping = _build_mapping(source, label, candidates)
            mappings.append(mapping)

            if mapping.status == "resolved" and mapping.matched_value:
                normalized_question = normalized_question.replace(mapping.source, mapping.matched_value)
                resolved_by_source[mapping.source] = mapping
            elif mapping.status == "ambiguous":
                needs_clarification = True
                if clarification_question is None:
                    clarification_question = _clarification_question(mapping)
            elif mapping.status == "unresolved":
                unresolved_terms.append(mapping.source)

        return TermResolutionResult(
            question=question,
            normalized_question=normalized_question,
            mappings=mappings,
            unresolved_terms=unresolved_terms,
            needs_clarification=needs_clarification,
            clarification_question=clarification_question,
        )

    def _candidates_for_term(
        self,
        *,
        label: str,
        search_terms: list[str],
        score_terms: tuple[str, ...],
        hint_terms: tuple[str, ...],
        fields: list[FieldSpec],
        max_candidates: int,
        context: dict[str, str] | None = None,
    ) -> list[TermCandidate]:
        scored: dict[tuple[str, str, str], TermCandidate] = {}
        for field in fields:
            if not _field_matches_mention(field, label, context):
                continue

            values = self._field_values(
                label=field.label,
                property=field.property,
                search_terms=search_terms,
                max_candidates=max_candidates,
                context=context,
            )
            for value in values:
                if not _valid_value(value):
                    continue
                score, match_type = _score_value(score_terms, hint_terms, value)
                if _is_contextual_org_unit_candidate(field, label, context) and score >= AMBIGUOUS_THRESHOLD:
                    score = max(score, 0.90)
                    match_type = f"contextual_org_unit_{match_type}"
                if score <= 0:
                    continue
                key = (field.label, field.property, value)
                candidate = TermCandidate(
                    label=field.label,
                    property=field.property,
                    value=value,
                    score=round(score, 4),
                    match_type=match_type,
                )
                previous = scored.get(key)
                if previous is None or candidate.score > previous.score:
                    scored[key] = candidate

        return _sort_candidates(scored.values(), label=label, context=context)[:max_candidates]

    def _field_values(
        self,
        *,
        label: str,
        property: str,
        search_terms: list[str],
        max_candidates: int,
        context: dict[str, str] | None = None,
    ) -> list[str]:
        if self._value_provider is not None:
            return self._value_provider(
                label=label,
                property=property,
                search_terms=search_terms,
                max_candidates=max_candidates,
                context=context,
            )
        if self._settings is None:
            return []

        org_name = (context or {}).get("org_name") if label in {"Department", "OrgUnit", "Position"} else None
        cypher = (
            f"MATCH (n:`{label}`)\n"
            f"WITH toString(n.`{property}`) AS value\n"
            "WHERE value IS NOT NULL\n"
            "  AND trim(value) <> \"\"\n"
            "  AND NOT trim(value) IN $invalid_values\n"
            "  AND ($org_name IS NULL OR n.org_name = $org_name)\n"
            "  AND any(term IN $search_terms WHERE toLower(value) CONTAINS toLower(term))\n"
            "RETURN DISTINCT value AS value\n"
            "LIMIT $limit"
        )
        driver = self._driver_factory(
            self._settings.neo4j.uri,
            auth=(self._settings.neo4j.username, self._settings.neo4j.password),
        )
        try:
            with driver.session(database=self._settings.neo4j.database) as session:
                result = session.run(
                    Query(cypher, timeout=self._settings.neo4j.timeout_seconds),
                    search_terms=search_terms,
                    invalid_values=sorted(INVALID_VALUES),
                    org_name=org_name,
                    limit=max_candidates,
                )
                values = []
                for row in result:
                    value = row["value"]
                    if value is not None:
                        values.append(str(value))
                return values
        finally:
            driver.close()


def _field_matches_mention(field: FieldSpec, label: str, context: dict[str, str] | None) -> bool:
    if field.label == label:
        return True
    return _is_contextual_org_unit_candidate(field, label, context)


def _is_contextual_org_unit_candidate(field: FieldSpec, label: str, context: dict[str, str] | None) -> bool:
    return bool(
        label == "Department"
        and context
        and field.label == "OrgUnit"
        and field.property == "org_unit_name"
    )


def _sort_candidates(
    candidates: Iterable[TermCandidate],
    *,
    label: str,
    context: dict[str, str] | None,
) -> list[TermCandidate]:
    def priority(candidate: TermCandidate) -> int:
        if label == "Department" and context and candidate.label == "OrgUnit":
            return 0
        return 1

    return sorted(candidates, key=lambda item: (priority(item), -item.score, item.value))


def _mentions_from_extraction(extraction: TermExtractionResult, question: str) -> list[ExtractedMention]:
    mentions: list[ExtractedMention] = []
    seen: set[tuple[str, str]] = set()
    sorted_mentions = sorted(
        extraction.mentions,
        key=lambda mention: (mention.span_start if mention.span_start is not None else len(question), mention.text),
    )
    for mention in sorted_mentions:
        source = mention.text.strip()
        if not source:
            continue
        label, _, _, _ = _term_details_from_mention(mention)
        key = (source, label)
        if key in seen:
            continue
        seen.add(key)
        mentions.append(mention)
    return mentions


def _context_for_source(
    source: str,
    extraction: TermExtractionResult,
    resolved_by_source: dict[str, TermMapping],
) -> dict[str, str] | None:
    for constraint in extraction.constraints:
        if constraint.source != source or constraint.relation != "belongs_to_org":
            continue
        target_mapping = resolved_by_source.get(constraint.target)
        if target_mapping and target_mapping.matched_value:
            return {"org_name": target_mapping.matched_value}
    return None


def _term_details_from_mention(
    mention: ExtractedMention,
) -> tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    source = mention.text.strip()
    alias = term_alias(source)
    if alias is not None:
        return alias.label, alias.search_terms, alias.score_terms, ()

    hint_terms = tuple(_hint_terms_for(source, mention.search_hints))
    search_terms = tuple(_merge_terms(_search_terms_for(source), list(hint_terms)))
    return mention.type, search_terms, (source,), hint_terms


def _search_terms_for(source: str) -> list[str]:
    terms = [source]
    normalized = _normalize(source)
    if len(normalized) >= 3:
        terms.append(source[:2])
    return list(dict.fromkeys(term for term in terms if term))


def _hint_terms_for(source: str, search_hints: list[str]) -> list[str]:
    source_norm = _normalize(source)
    terms: list[str] = []
    seen: set[str] = set()
    for hint in search_hints:
        text = str(hint).strip()
        if not text or len(text) > 40:
            continue
        key = _normalize(text)
        if not key or key == source_norm or key in seen:
            continue
        seen.add(key)
        terms.append(text)
        if len(terms) >= 5:
            break
    return terms


def _merge_terms(primary: list[str], hints: list[str]) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for term in [*primary, *hints]:
        text = str(term).strip()
        if not text:
            continue
        key = _normalize(text)
        if key in seen:
            continue
        seen.add(key)
        terms.append(text)
    return terms


def _schema_whitelist_fields(schema: SchemaResult) -> list[FieldSpec]:
    node_props = schema.structured_schema.get("node_props", {})
    fields: list[FieldSpec] = []
    for spec in WHITELIST:
        props = _properties_for_label(node_props, spec.label)
        if spec.property in props:
            fields.append(spec)
            continue
        if spec.label == "Title":
            for prop in sorted(props):
                prop_norm = prop.lower()
                if "title" in prop_norm or "职称" in prop_norm:
                    fields.append(FieldSpec(spec.label, prop))
                    break
    return fields


def _properties_for_label(node_props: object, label: str) -> set[str]:
    if not isinstance(node_props, dict):
        return set()
    raw_props = node_props.get(label, [])
    props: set[str] = set()
    if isinstance(raw_props, list):
        for item in raw_props:
            if isinstance(item, dict) and isinstance(item.get("property"), str):
                props.add(item["property"])
            elif isinstance(item, str):
                props.add(item)
    return props


def _build_mapping(source: str, label: str, candidates: list[TermCandidate]) -> TermMapping:
    if not candidates:
        prop = next((spec.property for spec in WHITELIST if spec.label == label), "")
        return TermMapping(
            source=source,
            label=label,
            property=prop,
            status="unresolved",
            candidates=[],
        )

    top = candidates[0]
    comparable_candidates = [
        candidate
        for candidate in candidates[1:]
        if candidate.label == top.label and candidate.property == top.property
    ]
    second_score = comparable_candidates[0].score if comparable_candidates else 0.0
    if top.score >= RESOLVE_THRESHOLD and top.score - second_score >= RESOLVE_MARGIN:
        return TermMapping(
            source=source,
            label=top.label,
            property=top.property,
            matched_value=top.value,
            confidence=top.score,
            candidates=candidates,
            status="resolved",
        )

    if top.score >= AMBIGUOUS_THRESHOLD:
        return TermMapping(
            source=source,
            label=top.label,
            property=top.property,
            confidence=top.score,
            candidates=candidates,
            status="ambiguous",
        )

    return TermMapping(
        source=source,
        label=top.label,
        property=top.property,
        candidates=candidates,
        status="unresolved",
    )


def _score_value(score_terms: tuple[str, ...], hint_terms: tuple[str, ...], value: str) -> tuple[float, str]:
    norm_value = _normalize(value)
    if not norm_value:
        return 0.0, "invalid"

    best: tuple[float, str] = (0.0, "none")
    for term in score_terms:
        score, match_type = _score_term(term, norm_value)
        if score > best[0]:
            best = (score, match_type)
    for term in hint_terms:
        score, match_type = _score_term(term, norm_value)
        if score > 0:
            score = min(score, 0.9)
            match_type = f"llm_hint_{match_type}"
        if score > best[0]:
            best = (score, match_type)
    return best


def _score_term(term: str, norm_value: str) -> tuple[float, str]:
    norm_term = _normalize(term)
    if not norm_term:
        return 0.0, "none"
    if norm_value == norm_term:
        return 1.0, "exact"
    if norm_term in norm_value:
        return 0.92, "contains"
    if norm_value in norm_term:
        return 0.82, "reverse_contains"
    ratio = SequenceMatcher(None, norm_term, norm_value).ratio()
    if ratio >= 0.45:
        return 0.50 + 0.45 * ratio, "fuzzy"
    return 0.0, "none"


def _normalize(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).lower().split())


def _valid_value(value: object) -> bool:
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and text not in INVALID_VALUES


def _clarification_question(mapping: TermMapping) -> str:
    values = [candidate.value for candidate in mapping.candidates[:3]]
    if len(values) <= 1:
        candidate_text = f"“{values[0]}”" if values else "现有候选值"
    elif len(values) == 2:
        candidate_text = f"“{values[0]}”或“{values[1]}”"
    else:
        candidate_text = "、".join(f"“{value}”" for value in values[:-1])
        candidate_text = f"{candidate_text}或“{values[-1]}”"
    return f"{mapping.source}可能对应{candidate_text}，请确认按哪个口径查询。"
