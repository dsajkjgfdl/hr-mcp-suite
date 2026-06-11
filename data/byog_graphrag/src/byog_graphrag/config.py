from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    root: Path
    output_dir: Path
    logs_dir: Path
    cache_dir: Path
    state_dir: Path
    entities_path: Path
    relationships_path: Path
    text_units_path: Path

    @classmethod
    def from_root(cls, root: Path) -> "ProjectPaths":
        resolved_root = root.resolve()
        output_dir = resolved_root / "output"
        logs_dir = resolved_root / "logs"
        cache_dir = resolved_root / "cache"
        state_dir = output_dir / "state"
        return cls(
            root=resolved_root,
            output_dir=output_dir,
            logs_dir=logs_dir,
            cache_dir=cache_dir,
            state_dir=state_dir,
            entities_path=output_dir / "entities.parquet",
            relationships_path=output_dir / "relationships.parquet",
            text_units_path=output_dir / "text_units.parquet",
        )


@dataclass(frozen=True, slots=True)
class Neo4jSettings:
    uri: str
    username: str
    password: str
    database: str | None


@dataclass(frozen=True, slots=True)
class ExportFlags:
    include_contract_details: bool = True
    include_performance_details: bool = True
    include_social_relations: bool = False


@dataclass(frozen=True, slots=True)
class ProjectSettings:
    paths: ProjectPaths
    neo4j: Neo4jSettings | None
    flags: ExportFlags


def load_project_settings(root: Path, require_neo4j: bool = True) -> ProjectSettings:
    load_dotenv(root / ".env", override=False)
    neo4j: Neo4jSettings | None = None
    if require_neo4j:
        neo4j = Neo4jSettings(
            uri=os.environ["BYOG_NEO4J_URI"],
            username=os.environ["BYOG_NEO4J_USERNAME"],
            password=os.environ["BYOG_NEO4J_PASSWORD"],
            database=os.environ.get("BYOG_NEO4J_DATABASE"),
        )
    return ProjectSettings(
        paths=ProjectPaths.from_root(root),
        neo4j=neo4j,
        flags=ExportFlags(),
    )
