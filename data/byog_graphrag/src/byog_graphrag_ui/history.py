from __future__ import annotations

from dataclasses import dataclass

from .query_service import QueryResult


@dataclass(slots=True)
class LatestQueryStore:
    latest: QueryResult | None = None

    def set(self, result: QueryResult) -> None:
        self.latest = result

    def get(self) -> QueryResult | None:
        return self.latest
