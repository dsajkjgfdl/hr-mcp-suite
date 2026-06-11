from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from .config import ServerSettings, apply_runtime_environment
from .formatter import GraphRAGStrategy, build_answer_payload
from .router import decide_strategy


QueryRunner = Callable[..., Awaitable[dict[str, Any]]]
logger = logging.getLogger(__name__)


def _default_query_runner(settings: ServerSettings) -> QueryRunner:
    from .runtime_query import run_query

    async def _run(**kwargs: Any) -> dict[str, Any]:
        return await run_query(settings=settings, **kwargs)

    return _run


def load_entity_titles(settings: ServerSettings) -> set[str]:
    import pandas as pd

    frame = pd.read_parquet(settings.entities_path, columns=["title"])
    return {
        str(value).strip().lower()
        for value in frame["title"].dropna().tolist()
        if str(value).strip()
    }


class GraphRAGQAService:
    def __init__(
        self,
        *,
        settings: ServerSettings,
        entity_titles: set[str] | None = None,
        query_runner: QueryRunner | None = None,
    ) -> None:
        self._settings = settings
        self._entity_titles = entity_titles if entity_titles is not None else load_entity_titles(settings)
        self._query_runner = query_runner or _default_query_runner(settings)

    @classmethod
    def from_settings(cls, settings: ServerSettings) -> GraphRAGQAService:
        apply_runtime_environment(settings)
        return cls(settings=settings)

    async def _run_once(
        self,
        question: str,
        strategy: GraphRAGStrategy,
        *,
        timeout_seconds: float | None = None,
        community_level: int | None = None,
        dynamic_community_selection: bool = False,
    ) -> dict[str, Any]:
        resolved_community_level = community_level
        if strategy != "global" and resolved_community_level is None:
            resolved_community_level = 1
        timeout = timeout_seconds or self._settings.query_timeout_seconds
        async with asyncio.timeout(timeout):
            raw = await self._query_runner(
                query=question,
                query_type=strategy,
                response_type="Multiple Paragraphs",
                community_level=resolved_community_level,
                dynamic_community_selection=dynamic_community_selection,
            )
        payload = build_answer_payload(
            question=question,
            answer=raw.get("response", ""),
            strategy=strategy,
            context_data=raw.get("context_data", {}),
            context_counts=raw.get("context_counts", {}),
        )
        return payload.model_dump()

    async def _run_global(self, question: str) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self._settings.global_total_timeout_seconds):
                try:
                    return await self._run_once(
                        question,
                        "global",
                        timeout_seconds=self._settings.global_primary_timeout_seconds,
                    )
                except TimeoutError:
                    logger.warning(
                        "Global GraphRAG query timed out after %.1fs; falling back to level 0 dynamic selection",
                        self._settings.global_primary_timeout_seconds,
                    )
                    fallback = await self._run_once(
                        question,
                        "global",
                        timeout_seconds=self._settings.global_fallback_timeout_seconds,
                        community_level=0,
                        dynamic_community_selection=True,
                    )
                    fallback["notes"].append(
                        "The full global search timed out; this answer uses a level-0 dynamic-selection fallback."
                    )
                    return fallback
        except TimeoutError as exc:
            raise RuntimeError(
                f"GraphRAG global query timed out after {self._settings.global_total_timeout_seconds:g} seconds"
            ) from exc

    @staticmethod
    def _fallback_strategy(strategy: str) -> str | None:
        if strategy == "local":
            return "drift"
        if strategy == "global":
            return "local"
        return None

    async def answer_question(self, question: str) -> dict[str, Any]:
        route = decide_strategy(question, entity_titles=self._entity_titles)
        strategy = cast(GraphRAGStrategy, route.strategy)
        primary = await self._run_global(question) if strategy == "global" else await self._run_once(question, strategy)

        weak_primary = primary["evidence_status"] == "insufficient" or (
            primary["evidence_status"] == "partial" and primary["confidence"] == "low"
        )
        fallback = self._fallback_strategy(strategy)
        if not weak_primary or fallback is None:
            return primary

        secondary = await self._run_once(question, cast(GraphRAGStrategy, fallback))
        if secondary["confidence"] == "high" or secondary["evidence_status"] == "sufficient":
            return secondary
        if secondary["evidence_status"] == "partial" and primary["evidence_status"] == "insufficient":
            return secondary
        return primary

    async def answer_with_strategy(self, question: str, strategy: GraphRAGStrategy) -> dict[str, Any]:
        if strategy == "global":
            return await self._run_global(question)
        return await self._run_once(question, strategy)

    async def query_basic(self, question: str) -> dict[str, Any]:
        return await self.answer_with_strategy(question, "basic")

    async def query_local(self, question: str) -> dict[str, Any]:
        return await self.answer_with_strategy(question, "local")

    async def query_global(self, question: str) -> dict[str, Any]:
        return await self.answer_with_strategy(question, "global")

    async def query_drift(self, question: str) -> dict[str, Any]:
        return await self.answer_with_strategy(question, "drift")

    @staticmethod
    def _run_sync(factory: Callable[[], Awaitable[dict[str, Any]]], error_message: str) -> dict[str, Any]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError(error_message)
        return asyncio.run(factory())

    def answer_question_sync(self, question: str) -> dict[str, Any]:
        return self._run_sync(
            lambda: self.answer_question(question),
            "answer_question_sync() cannot be used from a running event loop; await answer_question() instead",
        )

    def query_basic_sync(self, question: str) -> dict[str, Any]:
        return self._run_sync(
            lambda: self.query_basic(question),
            "query_basic_sync() cannot be used from a running event loop; await query_basic() instead",
        )

    def query_local_sync(self, question: str) -> dict[str, Any]:
        return self._run_sync(
            lambda: self.query_local(question),
            "query_local_sync() cannot be used from a running event loop; await query_local() instead",
        )

    def query_global_sync(self, question: str) -> dict[str, Any]:
        return self._run_sync(
            lambda: self.query_global(question),
            "query_global_sync() cannot be used from a running event loop; await query_global() instead",
        )

    def query_drift_sync(self, question: str) -> dict[str, Any]:
        return self._run_sync(
            lambda: self.query_drift(question),
            "query_drift_sync() cannot be used from a running event loop; await query_drift() instead",
        )
