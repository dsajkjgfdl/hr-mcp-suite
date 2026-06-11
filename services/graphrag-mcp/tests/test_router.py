from graphrag_mcp.router import decide_strategy


def test_routes_summary_question_to_global() -> None:
    decision = decide_strategy(
        "High-performing employees are mainly concentrated in which departments, and what patterns do they share?"
    )

    assert decision.strategy == "global"
    assert "matched_global_summary" in decision.matched_rules


def test_routes_precise_entity_question_to_local() -> None:
    decision = decide_strategy(
        "What is the relationship between Zhang San and Li Si?",
        entity_titles={"zhang san", "li si", "wang wu"},
    )

    assert decision.strategy == "local"
    assert "matched_entity_focus" in decision.matched_rules


def test_routes_exploratory_question_to_drift() -> None:
    decision = decide_strategy(
        "What other clues around employee attrition can the graph help us discover?"
    )

    assert decision.strategy == "drift"
    assert "matched_drift_exploration" in decision.matched_rules


def test_routes_drift_question_to_drift_even_with_local_entity_signal() -> None:
    decision = decide_strategy(
        "What other clues and possible reasons around employee attrition can the graph help us discover about Zhang San?",
        entity_titles={"zhang san"},
    )

    assert decision.strategy == "drift"
    assert "matched_drift_exploration" in decision.matched_rules
    assert "matched_entity_focus" in decision.matched_rules


def test_does_not_match_entity_title_inside_unrelated_word() -> None:
    decision = decide_strategy("Tell me about annual retention situation.", entity_titles={"ann"})

    assert decision.strategy == "local"
    assert "matched_entity_focus" not in decision.matched_rules


def test_defaults_to_local_when_scores_are_close() -> None:
    decision = decide_strategy("Which departments are employees concentrated in?")

    assert decision.strategy == "local"
    assert "matched_global_distribution" in decision.matched_rules
