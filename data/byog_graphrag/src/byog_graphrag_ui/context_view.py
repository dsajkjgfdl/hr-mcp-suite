from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ContextSection:
    key: str
    title: str
    rows: list[dict[str, Any]]


def build_context_sections(
    context_data: dict[str, list[dict[str, Any]]],
) -> list[ContextSection]:
    ordered_keys = ["entities", "relationships", "sources", "reports", "claims"]
    titles = {
        "entities": "Entities",
        "relationships": "Relationships",
        "sources": "Sources",
        "reports": "Reports",
        "claims": "Claims",
    }
    return [
        ContextSection(
            key=key,
            title=titles[key],
            rows=list(context_data.get(key, [])),
        )
        for key in ordered_keys
    ]
