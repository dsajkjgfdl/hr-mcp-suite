from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pandas as pd

import graphrag.api as graphrag_api
from graphrag.config.load_config import load_config
from graphrag.config.models.graph_rag_config import GraphRagConfig
from graphrag.data_model.data_reader import DataReader
from graphrag.utils.api import reformat_context_data
from graphrag_storage import create_storage
from graphrag_storage.tables.table_provider_factory import create_table_provider

from .config import ServerSettings


data_cache: dict[tuple[str, str], dict[str, Any]] = {}
data_cache_lock = asyncio.Lock()


def clear_query_cache() -> None:
    data_cache.clear()


def _cache_key(settings: ServerSettings) -> tuple[str, str]:
    return (str(settings.dataset_root), str(settings.output_dir))


def _normalize_community_level(query_type: str, community_level: int | None) -> int | None:
    if query_type == "global":
        return community_level
    return 1 if community_level is None else community_level


def _json_safe(value: Any, preview_rows: int = 20) -> Any:
    if isinstance(value, pd.DataFrame):
        preview = value.head(preview_rows)
        preview_records = json.loads(
            preview.to_json(orient="records", force_ascii=False, date_format="iso")
        )
        return {
            "type": "dataframe",
            "row_count": int(len(value)),
            "columns": list(value.columns),
            "preview": preview_records,
            "truncated": len(value) > preview_rows,
        }

    if isinstance(value, pd.Series):
        preview = value.head(preview_rows)
        preview_values = json.loads(preview.to_json(force_ascii=False, date_format="iso"))
        return {
            "type": "series",
            "row_count": int(len(value)),
            "preview": preview_values,
            "truncated": len(value) > preview_rows,
        }

    if isinstance(value, dict):
        return {str(key): _json_safe(item, preview_rows) for key, item in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item, preview_rows) for item in value]

    if isinstance(value, Path):
        return str(value)

    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(), preview_rows)

    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except TypeError:
        return str(value)


def _format_context(context: Any) -> str:
    try:
        return json.dumps(_json_safe(context), ensure_ascii=False, indent=2)
    except Exception:
        return str(context)


def _stringify_response(response: Any) -> str:
    if isinstance(response, str):
        return response
    return json.dumps(_json_safe(response), ensure_ascii=False, indent=2)


def _default_context_payload() -> dict[str, list[Any]]:
    return {
        "reports": [],
        "entities": [],
        "relationships": [],
        "claims": [],
        "sources": [],
    }


def _normalize_context_data(context: Any) -> dict[str, Any]:
    payload = _default_context_payload()

    if not isinstance(context, dict):
        if context:
            payload["raw"] = _json_safe(context)
        return payload

    try:
        normalized = reformat_context_data(context)
    except Exception:
        normalized = _json_safe(context)

    if isinstance(normalized, dict):
        for key, value in normalized.items():
            payload[str(key)] = value

    return payload


def _count_context_records(context_data: dict[str, Any]) -> dict[str, int]:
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


async def _resolve_output_tables(
    config: GraphRagConfig,
    required_tables: list[str],
    optional_tables: list[str] | None = None,
) -> dict[str, Any]:
    storage = create_storage(config.output_storage)
    table_provider = create_table_provider(config.table_provider, storage=storage)
    reader = DataReader(table_provider)

    required_values = await asyncio.gather(*(getattr(reader, name)() for name in required_tables))
    result = {name: value for name, value in zip(required_tables, required_values)}

    for name in optional_tables or []:
        if await table_provider.has(name):
            result[name] = await getattr(reader, name)()
        else:
            result[name] = None

    return result


async def load_data(*, settings: ServerSettings, force_reload: bool = False) -> dict[str, Any]:
    current_cache_key = _cache_key(settings)

    async with data_cache_lock:
        if not force_reload and current_cache_key in data_cache:
            return data_cache[current_cache_key]

        config = load_config(
            root_dir=settings.dataset_root,
            cli_overrides={"output_storage": {"base_dir": str(settings.output_dir)}},
        )
        tables = await _resolve_output_tables(
            config=config,
            required_tables=[
                "entities",
                "communities",
                "community_reports",
                "text_units",
                "relationships",
            ],
            optional_tables=["covariates"],
        )

        payload = {
            "cache_key": current_cache_key,
            "root_dir": settings.dataset_root,
            "output_dir": settings.output_dir,
            "config": config,
            **tables,
        }
        data_cache[current_cache_key] = payload
        return payload


async def _execute_query(
    *,
    settings: ServerSettings,
    query: str,
    query_type: str,
    response_type: str,
    community_level: int | None,
    dynamic_community_selection: bool,
) -> tuple[Any, Any]:
    data = await load_data(settings=settings)
    resolved_community_level = _normalize_community_level(query_type, community_level)

    if query_type == "local":
        return await graphrag_api.local_search(
            config=data["config"],
            entities=data["entities"],
            communities=data["communities"],
            community_reports=data["community_reports"],
            text_units=data["text_units"],
            relationships=data["relationships"],
            covariates=data["covariates"],
            community_level=resolved_community_level,
            response_type=response_type,
            query=query,
        )

    if query_type == "global":
        return await graphrag_api.global_search(
            config=data["config"],
            entities=data["entities"],
            communities=data["communities"],
            community_reports=data["community_reports"],
            community_level=resolved_community_level,
            dynamic_community_selection=dynamic_community_selection,
            response_type=response_type,
            query=query,
        )

    if query_type == "drift":
        return await graphrag_api.drift_search(
            config=data["config"],
            entities=data["entities"],
            communities=data["communities"],
            community_reports=data["community_reports"],
            text_units=data["text_units"],
            relationships=data["relationships"],
            community_level=resolved_community_level,
            response_type=response_type,
            query=query,
        )

    if query_type == "basic":
        return await graphrag_api.basic_search(
            config=data["config"],
            text_units=data["text_units"],
            response_type=response_type,
            query=query,
        )

    raise ValueError(f"Unsupported query type: {query_type}")


async def run_query(
    *,
    settings: ServerSettings,
    query: str,
    query_type: str = "local",
    response_type: str = "Multiple Paragraphs",
    community_level: int | None = 1,
    dynamic_community_selection: bool = False,
) -> dict[str, Any]:
    response, context = await _execute_query(
        settings=settings,
        query=query,
        query_type=query_type,
        response_type=response_type,
        community_level=community_level,
        dynamic_community_selection=dynamic_community_selection,
    )

    normalized_context_data = _normalize_context_data(context)
    return {
        "query": query,
        "response": _stringify_response(response),
        "query_type": query_type,
        "context": _format_context(context),
        "context_data": normalized_context_data,
        "context_counts": _count_context_records(normalized_context_data),
    }
