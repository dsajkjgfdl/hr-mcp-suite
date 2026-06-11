import builtins
import importlib
import asyncio
import sys
import time
from pathlib import Path

import pytest

from graphrag_mcp.config import ServerSettings


def _load_service_module():
    return importlib.import_module("graphrag_mcp.service")


def _build_settings(tmp_path: Path, **overrides) -> ServerSettings:
    dataset_root = tmp_path / "hr_agent"
    output_dir = dataset_root / "output"
    return ServerSettings(
        dataset_root=dataset_root,
        settings_path=dataset_root / "settings.yaml",
        output_dir=output_dir,
        entities_path=output_dir / "entities.parquet",
        **overrides,
    )


def test_service_module_imports_without_pandas_when_entity_titles_are_injected(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__

    def blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "pandas":
            raise ModuleNotFoundError("No module named 'pandas'")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.delitem(sys.modules, "graphrag_mcp.service", raising=False)
    monkeypatch.setattr(builtins, "__import__", blocked_import)

    service_module = _load_service_module()

    GraphRAGQAService = service_module.GraphRAGQAService
    GraphRAGQAService(
        settings=ServerSettings(
            dataset_root=Path("./hr_agent"),
            settings_path=Path("./hr_agent/settings.yaml"),
            output_dir=Path("./hr_agent/output"),
            entities_path=Path("./hr_agent/output/entities.parquet"),
        ),
        entity_titles=set(),
        query_runner=lambda **_: None,
    )


def test_default_query_runner_uses_local_runtime_without_hr_agent_visualization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    original_import = builtins.__import__

    def blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "fastapi" or name.startswith("hr_agent.visualization"):
            raise ModuleNotFoundError(f"Blocked import: {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked_import)

    service_module = _load_service_module()
    runner = service_module._default_query_runner(_build_settings(tmp_path))

    assert callable(runner)


@pytest.mark.asyncio
async def test_local_strategy_falls_back_to_drift_when_evidence_is_insufficient(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(tmp_path)

    calls: list[str] = []

    async def fake_query_runner(**kwargs):
        calls.append(kwargs["query_type"])
        if kwargs["query_type"] == "local":
            return {
                "response": "I cannot confirm the answer from the current graph evidence.",
                "context_data": {"reports": [], "entities": [], "relationships": [], "sources": [], "claims": []},
                "context_counts": {},
            }
        return {
            "response": "The graph suggests attrition risk clusters around compensation and manager transitions.",
            "context_data": {"reports": [{"id": "report-1", "title": "Attrition risk", "summary": "Compensation and manager transitions co-occur."}]},
            "context_counts": {"reports": 1},
        }

    service = GraphRAGQAService(
        settings=settings,
        entity_titles={"zhang san", "li si"},
        query_runner=fake_query_runner,
    )

    result = await service.answer_question("What is the relationship between Zhang San and Li Si?")

    assert calls == ["local", "drift"]
    assert result["strategy"] == "drift"
    assert result["evidence_status"] == "partial"


@pytest.mark.asyncio
async def test_global_strategy_does_not_fall_back_when_evidence_is_sufficient(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(tmp_path)

    calls: list[str] = []

    async def fake_query_runner(**kwargs):
        calls.append(kwargs["query_type"])
        return {
            "response": "High-performing employees cluster in Sales and Operations.",
            "context_data": {
                "reports": [{"id": "report-1", "title": "High performers", "summary": "Sales and Operations dominate."}],
                "entities": [{"id": "entity-1", "title": "Sales", "description": "Top-contributing department"}],
            },
            "context_counts": {"reports": 1, "entities": 1},
        }

    service = GraphRAGQAService(settings=settings, entity_titles=set(), query_runner=fake_query_runner)
    result = await service.answer_question("Overall, where are high-performing employees concentrated?")

    assert calls == ["global"]
    assert result["strategy"] == "global"
    assert result["confidence"] == "high"


@pytest.mark.asyncio
async def test_answer_with_strategy_runs_basic_query_without_router_or_fallback(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(tmp_path)

    calls: list[str] = []

    async def fake_query_runner(**kwargs):
        calls.append(kwargs["query_type"])
        return {
            "response": "福建火炬电子科技股份有限公司出现在员工任职片段中。",
            "context_data": {
                "sources": [
                    {
                        "id": "source-1",
                        "title": "员工任职片段",
                        "text": "福建火炬电子科技股份有限公司。",
                        "score": 0.92,
                    }
                ],
            },
            "context_counts": {"sources": 1},
        }

    service = GraphRAGQAService(
        settings=settings,
        entity_titles={"unrelated employee"},
        query_runner=fake_query_runner,
    )

    result = await service.answer_with_strategy("福建火炬电子科技股份有限公司在哪里出现过？", "basic")

    assert calls == ["basic"]
    assert result["strategy"] == "basic"
    assert result["question"] == "福建火炬电子科技股份有限公司在哪里出现过？"
    assert result["evidence_status"] == "partial"


@pytest.mark.asyncio
async def test_primary_answer_is_retained_when_fallback_is_not_better(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(tmp_path)

    calls: list[str] = []

    async def fake_query_runner(**kwargs):
        calls.append(kwargs["query_type"])
        return {
            "response": "The graph does not provide enough evidence to answer this confidently.",
            "context_data": {"reports": [], "entities": [], "relationships": [], "sources": [], "claims": []},
            "context_counts": {},
        }

    service = GraphRAGQAService(
        settings=settings,
        entity_titles={"zhang san", "li si"},
        query_runner=fake_query_runner,
    )

    result = await service.answer_question("What is the relationship between Zhang San and Li Si?")

    assert calls == ["local", "drift"]
    assert result["strategy"] == "local"
    assert result["evidence_status"] == "insufficient"


@pytest.mark.asyncio
async def test_answer_question_sync_raises_clear_error_in_running_event_loop(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(tmp_path)

    async def fake_query_runner(**kwargs):
        return {
            "response": "High-performing employees cluster in Sales and Operations.",
            "context_data": {
                "reports": [{"id": "report-1", "title": "High performers", "summary": "Sales and Operations dominate."}],
                "entities": [{"id": "entity-1", "title": "Sales", "description": "Top-contributing department"}],
            },
            "context_counts": {"reports": 1, "entities": 1},
        }

    service = GraphRAGQAService(settings=settings, entity_titles=set(), query_runner=fake_query_runner)

    with pytest.raises(
        RuntimeError,
        match="answer_question_sync\\(\\) cannot be used from a running event loop; await answer_question\\(\\) instead",
    ):
        service.answer_question_sync("Overall, where are high-performing employees concentrated?")


@pytest.mark.asyncio
async def test_global_query_timeout_falls_back_to_level_zero_dynamic_selection(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(
        tmp_path,
        global_primary_timeout_seconds=0.01,
        global_fallback_timeout_seconds=0.2,
        global_total_timeout_seconds=0.3,
    )
    calls: list[tuple[int | None, bool]] = []

    async def fake_query_runner(**kwargs):
        calls.append((kwargs["community_level"], kwargs["dynamic_community_selection"]))
        if len(calls) == 1:
            await asyncio.sleep(1)
        return {
            "response": "The group is concentrated around several operating companies.",
            "context_data": {
                "reports": [
                    {"id": "report-1", "title": "Group overview", "summary": "Operating companies dominate."}
                ]
            },
            "context_counts": {"reports": 1},
        }

    service = GraphRAGQAService(settings=settings, entity_titles=set(), query_runner=fake_query_runner)

    result = await service.query_global("Analyze the group's recent development.")

    assert calls == [(None, False), (0, True)]
    assert result["strategy"] == "global"
    assert "level-0 dynamic-selection fallback" in result["notes"][-1]


@pytest.mark.asyncio
async def test_global_query_obeys_total_timeout(tmp_path: Path) -> None:
    GraphRAGQAService = _load_service_module().GraphRAGQAService
    settings = _build_settings(
        tmp_path,
        global_primary_timeout_seconds=0.02,
        global_fallback_timeout_seconds=1,
        global_total_timeout_seconds=0.05,
    )

    async def slow_query_runner(**kwargs):
        await asyncio.sleep(1)
        return {}

    service = GraphRAGQAService(settings=settings, entity_titles=set(), query_runner=slow_query_runner)
    started = time.perf_counter()

    with pytest.raises(RuntimeError, match="GraphRAG global query timed out"):
        await service.query_global("Analyze the group's recent development.")

    assert time.perf_counter() - started < 0.2
