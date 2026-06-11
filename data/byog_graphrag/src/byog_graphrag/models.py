from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class EntityRow:
    id: str
    title: str
    type: str
    description: str
    human_readable_id: int = 0
    text_unit_ids: list[str] = field(default_factory=list)
    frequency: int = 0
    degree: int = 0


@dataclass(frozen=True, slots=True)
class RelationshipRow:
    id: str
    source: str
    target: str
    description: str
    weight: float
    human_readable_id: int = 0
    combined_degree: int = 0
    text_unit_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TextUnitRow:
    id: str
    human_readable_id: int
    text: str
    n_tokens: int
    document_id: str
    entity_ids: list[str] = field(default_factory=list)
    relationship_ids: list[str] = field(default_factory=list)
    covariate_ids: list[str] = field(default_factory=list)
