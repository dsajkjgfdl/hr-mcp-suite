from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


_SPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[，。！？、,.;:!?()\[\]{}\"']")

_GLOBAL_PATTERNS = [
    (re.compile(r"\b(main|overall|summary|trend|patterns?)\b"), 3, "matched_global_summary"),
    (re.compile(r"\b(concentrated|distribution|across departments)\b"), 2, "matched_global_distribution"),
]
_LOCAL_PATTERNS = [
    (re.compile(r"\b(what is the relationship|who is|which department|belongs to)\b"), 3, "matched_local_fact"),
    (re.compile(r"\b(what does|who reports to|what role)\b"), 2, "matched_local_attribute"),
]
_DRIFT_PATTERNS = [
    (re.compile(r"\b(other clues|what else|discover|related clues)\b"), 3, "matched_drift_exploration"),
    (re.compile(r"\b(possible reasons|possible causes)\b"), 2, "matched_drift_reasoning"),
]


@dataclass(frozen=True)
class RouteDecision:
    strategy: str
    scores: dict[str, int]
    matched_rules: list[str]


def normalize_text(text: str) -> str:
    lowered = text.strip().lower()
    without_punct = _PUNCT_RE.sub(" ", lowered)
    return _SPACE_RE.sub(" ", without_punct).strip()


def _contains_phrase(text: str, phrase: str) -> bool:
    text_tokens = text.split()
    phrase_tokens = phrase.split()
    if not phrase_tokens or len(phrase_tokens) > len(text_tokens):
        return False

    phrase_length = len(phrase_tokens)
    for index in range(len(text_tokens) - phrase_length + 1):
        if text_tokens[index : index + phrase_length] == phrase_tokens:
            return True
    return False


def decide_strategy(question: str, entity_titles: Iterable[str] = ()) -> RouteDecision:
    normalized = normalize_text(question)
    matched_rules: list[str] = []
    scores = {"local": 1, "global": 0, "drift": 0}

    for pattern, weight, rule_name in _GLOBAL_PATTERNS:
        if pattern.search(normalized):
            scores["global"] += weight
            matched_rules.append(rule_name)

    for pattern, weight, rule_name in _LOCAL_PATTERNS:
        if pattern.search(normalized):
            scores["local"] += weight
            matched_rules.append(rule_name)

    for pattern, weight, rule_name in _DRIFT_PATTERNS:
        if pattern.search(normalized):
            scores["drift"] += weight
            matched_rules.append(rule_name)

    matched_entities = [title for title in {normalize_text(item) for item in entity_titles} if title and _contains_phrase(normalized, title)]
    if 1 <= len(matched_entities) <= 2:
        scores["local"] += 2
        matched_rules.append("matched_entity_focus")

    if scores["global"] >= scores["local"] + 2 and scores["global"] >= scores["drift"]:
        strategy = "global"
    elif scores["drift"] >= scores["local"] + 2 and scores["drift"] > scores["global"]:
        strategy = "drift"
    else:
        strategy = "local"

    return RouteDecision(strategy=strategy, scores=scores, matched_rules=matched_rules)
