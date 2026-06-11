from graphrag_mcp.formatter import build_answer_payload


def test_build_answer_payload_extracts_ranked_evidence() -> None:
    payload = build_answer_payload(
        question="What are the main collaboration bottlenecks?",
        answer="The main bottleneck is cross-department handoff latency.",
        strategy="global",
        context_data={
            "reports": [
                {"id": "report-1", "title": "Cross-department handoff", "summary": "Handoffs across HR and Finance slow approvals.", "score": 0.10},
                {"id": "report-2", "title": "Review queue", "summary": "Approvals wait in a backlog.", "score": 0.20},
                {"id": "report-3", "title": "Escalation delay", "summary": "Escalations add another day.", "score": 0.30},
                {"id": "report-4", "title": "Budget review", "summary": "Budget reviews slow signoff.", "score": 0.40},
                {"id": "report-5", "title": "Policy review", "summary": "Policy checks introduce friction.", "score": 0.50},
                {"id": "report-6", "title": "Highest relevance report", "summary": "This report should still rank first globally.", "score": 0.95},
            ],
            "entities": [
                {"id": "entity-1", "title": "Finance", "description": "Finance approval owner", "score": 0.99}
            ],
            "relationships": [],
            "sources": [],
            "claims": [],
        },
        context_counts={"reports": 6, "entities": 1},
    )

    assert payload.evidence_status == "sufficient"
    assert payload.confidence == "high"
    assert [item.source_id for item in payload.evidence_summary] == [
        "entity-1",
        "report-6",
        "report-5",
        "report-4",
        "report-3",
    ]


def test_build_answer_payload_marks_missing_evidence_as_insufficient() -> None:
    payload = build_answer_payload(
        question="Who owns the staffing plan?",
        answer="I cannot confirm the owner from the available graph evidence.",
        strategy="local",
        context_data={"reports": [], "entities": [], "relationships": [], "sources": [], "claims": []},
        context_counts={},
    )

    assert payload.evidence_status == "insufficient"
    assert payload.confidence == "low"
    assert payload.notes == ["Available graph evidence was not enough to support a confident answer."]


def test_build_answer_payload_marks_conflicting_answers_explicitly() -> None:
    payload = build_answer_payload(
        question="Who owns the staffing plan?",
        answer="The available graph evidence is conflicting, so ownership cannot be confirmed.",
        strategy="local",
        context_data={"reports": [{"id": "report-1", "title": "Ownership mismatch", "summary": "Two reports point to different owners."}]},
        context_counts={"reports": 1},
    )

    assert payload.evidence_status == "conflicting"
    assert payload.confidence == "low"
    assert payload.notes == ["The available graph evidence conflicts, so the answer must remain tentative."]


def test_build_answer_payload_does_not_flag_negated_conflict_phrases() -> None:
    payload = build_answer_payload(
        question="Is the staffing plan contested?",
        answer="There is no conflict and the reports are not contradictory.",
        strategy="local",
        context_data={"reports": [{"id": "report-1", "title": "Aligned reports", "summary": "Both reports say the same thing."}]},
        context_counts={"reports": 1},
    )

    assert payload.evidence_status == "partial"
    assert payload.confidence == "medium"
    assert payload.notes == ["The answer is based on limited graph evidence and should be treated as directional."]


def test_build_answer_payload_preserves_zero_score_and_ranks_it_last() -> None:
    payload = build_answer_payload(
        question="What are the main collaboration bottlenecks?",
        answer="The main bottleneck is cross-department handoff latency.",
        strategy="global",
        context_data={
            "reports": [
                {"id": "report-zero", "title": "Zero score report", "summary": "Relevant but uncited.", "score": 0.0},
                {"id": "report-high", "title": "High score report", "summary": "This should rank first.", "score": 0.8},
            ],
            "entities": [],
            "relationships": [],
            "sources": [],
            "claims": [],
        },
        context_counts={"reports": 2},
    )

    assert [item.source_id for item in payload.evidence_summary] == ["report-high", "report-zero"]
    assert payload.evidence_summary[1].relevance == 0.0


def test_build_answer_payload_uses_extracted_evidence_when_counts_are_missing() -> None:
    payload = build_answer_payload(
        question="What evidence exists?",
        answer="The graph shows supporting reports.",
        strategy="global",
        context_data={
            "reports": [
                {"id": "report-1", "title": "Support A", "summary": "First supporting report.", "score": 0.9},
                {"id": "report-2", "title": "Support B", "summary": "Second supporting report.", "score": 0.8},
            ],
            "entities": [],
            "relationships": [],
            "sources": [],
            "claims": [],
        },
        context_counts={},
    )

    assert payload.evidence_status == "sufficient"
    assert payload.confidence == "high"
