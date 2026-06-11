from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


GraphRAGStrategy = Literal["basic", "local", "global", "drift"]


class EvidenceItem(BaseModel):
    kind: Literal["report", "entity", "relationship", "source", "claim"]
    summary: str
    source_id: str
    relevance: float


class AnswerPayload(BaseModel):
    question: str
    answer: str
    evidence_summary: list[EvidenceItem] = Field(default_factory=list)
    evidence_status: Literal["sufficient", "partial", "insufficient", "conflicting"]
    confidence: Literal["high", "medium", "low"]
    strategy: GraphRAGStrategy
    notes: list[str] = Field(default_factory=list)


def _summarize_item(kind: str, item: dict[str, Any]) -> EvidenceItem:
    source_id = str(item.get("id") or item.get("source_id") or f"{kind}-unknown")
    title = str(item.get("title") or item.get("name") or "").strip()
    detail = str(item.get("summary") or item.get("description") or item.get("text") or "").strip()
    summary = title if not detail else f"{title}: {detail}" if title else detail
    rank = item.get("rank")
    if rank is None:
        rank = item.get("weight")
    if rank is None:
        rank = item.get("score")
    if rank is None:
        rank = 0.5

    return EvidenceItem(
        kind=kind,  # type: ignore[arg-type]
        source_id=source_id,
        summary=summary,
        relevance=float(rank),
    )


def _extract_evidence(context_data: dict[str, Any], limit: int = 5) -> list[EvidenceItem]:
    evidence: list[EvidenceItem] = []
    kind_map = {
        "reports": "report",
        "entities": "entity",
        "relationships": "relationship",
        "sources": "source",
        "claims": "claim",
    }
    for kind in ("reports", "entities", "relationships", "sources", "claims"):
        for item in context_data.get(kind, []):
            if isinstance(item, dict):
                evidence.append(_summarize_item(kind_map[kind], item))
    return sorted(evidence, key=lambda item: item.relevance, reverse=True)[:limit]


def build_answer_payload(
    *,
    question: str,
    answer: str,
    strategy: GraphRAGStrategy,
    context_data: dict[str, Any],
    context_counts: dict[str, int],
) -> AnswerPayload:
    evidence_summary = _extract_evidence(context_data)
    normalized_answer = answer.lower()
    has_negated_conflict_phrase = any(phrase in normalized_answer for phrase in ("no conflict", "not contradictory"))
    has_conflict_signal = (
        ("conflict" in normalized_answer or "contradict" in normalized_answer)
        and not has_negated_conflict_phrase
    )

    if has_conflict_signal:
        evidence_status = "conflicting"
        confidence = "low"
        notes = ["The available graph evidence conflicts, so the answer must remain tentative."]
    elif not evidence_summary:
        evidence_status = "insufficient"
        confidence = "low"
        notes = ["Available graph evidence was not enough to support a confident answer."]
    elif len(evidence_summary) >= 2:
        evidence_status = "sufficient"
        confidence = "high"
        notes = []
    else:
        evidence_status = "partial"
        confidence = "medium"
        notes = ["The answer is based on limited graph evidence and should be treated as directional."]

    return AnswerPayload(
        question=question,
        answer=answer,
        evidence_summary=evidence_summary,
        evidence_status=evidence_status,
        confidence=confidence,
        strategy=strategy,
        notes=notes,
    )
