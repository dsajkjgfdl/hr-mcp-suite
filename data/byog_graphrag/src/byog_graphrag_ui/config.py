from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class LabSettings:
    dataset_root: Path
    settings_path: Path
    output_dir: Path
    entities_path: Path
    relationships_path: Path
    text_units_path: Path
    lancedb_dir: Path


def resolve_lab_settings() -> LabSettings:
    default_root = Path(__file__).resolve().parents[2]
    dataset_root = Path(
        os.environ.get("BYOG_GRAPHRAG_ROOT", str(default_root))
    ).expanduser().resolve()
    output_dir = dataset_root / "output"
    return LabSettings(
        dataset_root=dataset_root,
        settings_path=dataset_root / "settings.yaml",
        output_dir=output_dir,
        entities_path=output_dir / "entities.parquet",
        relationships_path=output_dir / "relationships.parquet",
        text_units_path=output_dir / "text_units.parquet",
        lancedb_dir=output_dir / "lancedb",
    )
