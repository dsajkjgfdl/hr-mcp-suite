from __future__ import annotations

from typing import Any

from llama_index.graph_stores.neo4j import Neo4jPropertyGraphStore

from text2cypher.config import AppSettings
from text2cypher.core.models import SchemaResult


class SchemaService:
    def __init__(self, settings: AppSettings, graph_store_cls: type = Neo4jPropertyGraphStore) -> None:
        self._settings = settings
        self._graph_store_cls = graph_store_cls
        self._cached_result: SchemaResult | None = None

    def _build_graph_store(self):
        return self._graph_store_cls(
            username=self._settings.neo4j.username,
            password=self._settings.neo4j.password,
            url=self._settings.neo4j.uri,
            database=self._settings.neo4j.database,
            refresh_schema=True,
            sanitize_query_output=True,
            enhanced_schema=True,
            timeout=self._settings.neo4j.timeout_seconds,
        )

    def _build_result(self, graph_store: Any, *, refreshed: bool) -> SchemaResult:
        structured_schema = graph_store.get_schema()
        relationships = structured_schema.get("relationships", [])
        return SchemaResult(
            schema_text=graph_store.get_schema_str(),
            structured_schema=structured_schema,
            node_labels=sorted(structured_schema.get("node_props", {}).keys()),
            relationship_types=sorted({item["type"] for item in relationships}),
            refreshed=refreshed,
        )

    @staticmethod
    def _copy_result(result: SchemaResult) -> SchemaResult:
        return result.model_copy(deep=True)

    def prepare_schema(self, refresh: bool = False) -> SchemaResult:
        if self._cached_result is not None and not refresh:
            return self._copy_result(self._cached_result)

        graph_store = self._build_graph_store()
        try:
            result = self._build_result(graph_store, refreshed=refresh)
        finally:
            close = getattr(graph_store, "close", None)
            if callable(close):
                close()

        self._cached_result = result
        return self._copy_result(result)

    def get_schema(self, refresh: bool = False) -> SchemaResult:
        return self.prepare_schema(refresh=refresh)
