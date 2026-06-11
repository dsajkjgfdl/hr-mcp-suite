from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from enum import Enum
from threading import Event
from typing import Any, Protocol

from graphrag.api import global_search_streaming, local_search_streaming
from graphrag.callbacks.noop_query_callbacks import NoopQueryCallbacks
from graphrag.config.load_config import load_config
from graphrag.data_model.data_reader import DataReader
from graphrag.utils.api import reformat_context_data
from graphrag_storage import create_storage
from graphrag_storage.tables.table_provider_factory import create_table_provider

from .config import LabSettings, resolve_lab_settings


class QueryMode(str, Enum):
    LOCAL = "local"
    GLOBAL = "global"


@dataclass(slots=True)
class QueryResult:
    question: str
    mode: QueryMode
    answer: str
    status: str
    context_data: dict[str, Any]
    context_counts: dict[str, int] = field(default_factory=dict)


class QueryBackend(Protocol):
    async def stream_local(
        self,
        *,
        question: str,
        on_context: Callable[[dict[str, Any]], None],
        cancel_event: Event,
    ) -> AsyncIterator[str]: ...

    async def stream_global(
        self,
        *,
        question: str,
        on_context: Callable[[dict[str, Any]], None],
        cancel_event: Event,
    ) -> AsyncIterator[str]: ...


def _default_context_payload() -> dict[str, list[Any]]:
    return {
        "reports": [],
        "entities": [],
        "relationships": [],
        "claims": [],
        "sources": [],
    }


def normalize_context_data(context: Any) -> dict[str, Any]:
    payload = _default_context_payload()
    if not isinstance(context, dict):
        return payload

    try:
        normalized = reformat_context_data(context)
    except Exception:
        normalized = context

    if isinstance(normalized, dict):
        for key, value in normalized.items():
            payload[str(key)] = value
    return payload


def count_context_records(context_data: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for key, value in context_data.items():
        if isinstance(value, list):
            counts[key] = len(value)
        elif isinstance(value, dict):
            counts[key] = len(value)
        elif value is None:
            counts[key] = 0
        else:
            counts[key] = 1
    return counts


async def _resolve_tables(config) -> dict[str, Any]:
    storage = create_storage(config.output_storage)
    table_provider = create_table_provider(config.table_provider, storage=storage)
    reader = DataReader(table_provider)

    tables = {
        "entities": await reader.entities(),
        "communities": await reader.communities(),
        "community_reports": await reader.community_reports(),
        "text_units": await reader.text_units(),
        "relationships": await reader.relationships(),
    }
    if await table_provider.has("covariates"):
        tables["covariates"] = await reader.covariates()
    else:
        tables["covariates"] = None
    return tables


class GraphRAGBackend:
    def __init__(
        self,
        *,
        config,
        entities,
        communities,
        community_reports,
        text_units,
        relationships,
        covariates,
    ) -> None:
        self._config = config
        self._entities = entities
        self._communities = communities
        self._community_reports = community_reports
        self._text_units = text_units
        self._relationships = relationships
        self._covariates = covariates

    async def stream_local(
        self,
        *,
        question: str,
        on_context: Callable[[dict[str, Any]], None],
        cancel_event: Event,
    ) -> AsyncIterator[str]:
        callbacks = NoopQueryCallbacks()
        callbacks.on_context = on_context
        async for chunk in local_search_streaming(
            config=self._config,
            entities=self._entities,
            communities=self._communities,
            community_reports=self._community_reports,
            text_units=self._text_units,
            relationships=self._relationships,
            covariates=self._covariates,
            community_level=1,
            response_type="Multiple Paragraphs",
            query=question,
            callbacks=[callbacks],
        ):
            if cancel_event.is_set():
                break
            yield chunk

    async def stream_global(
        self,
        *,
        question: str,
        on_context: Callable[[dict[str, Any]], None],
        cancel_event: Event,
    ) -> AsyncIterator[str]:
        callbacks = NoopQueryCallbacks()
        callbacks.on_context = on_context
        async for chunk in global_search_streaming(
            config=self._config,
            entities=self._entities,
            communities=self._communities,
            community_reports=self._community_reports,
            community_level=None,
            dynamic_community_selection=False,
            response_type="Multiple Paragraphs",
            query=question,
            callbacks=[callbacks],
        ):
            if cancel_event.is_set():
                break
            yield chunk


async def build_graph_backend(settings: LabSettings | None = None) -> GraphRAGBackend:
    settings = settings or resolve_lab_settings()
    config = load_config(
        root_dir=settings.dataset_root,
        cli_overrides={"output_storage": {"base_dir": str(settings.output_dir)}},
    )
    tables = await _resolve_tables(config)
    return GraphRAGBackend(config=config, **tables)


async def run_query_stream(
    *,
    backend: QueryBackend,
    mode: QueryMode,
    question: str,
    cancel_event: Event,
    on_chunk: Callable[[str], None] | None = None,
) -> QueryResult:
    raw_context: dict[str, Any] = {}
    pieces: list[str] = []

    def on_context(payload: dict[str, Any]) -> None:
        raw_context.clear()
        raw_context.update(payload)

    stream = backend.stream_local if mode is QueryMode.LOCAL else backend.stream_global
    async for chunk in stream(
        question=question,
        on_context=on_context,
        cancel_event=cancel_event,
    ):
        if cancel_event.is_set():
            normalized = normalize_context_data(raw_context)
            return QueryResult(
                question=question,
                mode=mode,
                answer="".join(pieces),
                status="cancelled",
                context_data=normalized,
                context_counts=count_context_records(normalized),
            )
        if on_chunk is not None:
            on_chunk(chunk)
        pieces.append(chunk)

    normalized = normalize_context_data(raw_context)
    return QueryResult(
        question=question,
        mode=mode,
        answer="".join(pieces),
        status="completed",
        context_data=normalized,
        context_counts=count_context_records(normalized),
    )
