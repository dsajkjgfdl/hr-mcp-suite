from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd


@dataclass(frozen=True, slots=True)
class StrictStatePaths:
    root: Path
    state_dir: Path
    applied_delta_path: Path
    row_ownership_path: Path
    anchor_membership_path: Path

    @classmethod
    def from_root(cls, root: Path) -> "StrictStatePaths":
        resolved_root = root.resolve()
        state_dir = resolved_root / "output" / "state"
        return cls(
            root=resolved_root,
            state_dir=state_dir,
            applied_delta_path=state_dir / "applied_delta.json",
            row_ownership_path=state_dir / "row_ownership.parquet",
            anchor_membership_path=state_dir / "anchor_membership.parquet",
        )


def write_applied_delta(paths: StrictStatePaths, payload: dict[str, Any]) -> None:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    paths.applied_delta_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def read_applied_delta(paths: StrictStatePaths) -> dict[str, Any] | None:
    if not paths.applied_delta_path.exists():
        return None
    return json.loads(paths.applied_delta_path.read_text(encoding="utf-8"))


def write_row_ownership(paths: StrictStatePaths, frame: pd.DataFrame) -> None:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(paths.row_ownership_path, index=False)


def read_row_ownership(paths: StrictStatePaths) -> pd.DataFrame:
    if not paths.row_ownership_path.exists():
        return pd.DataFrame(columns=["table_name", "row_id", "owner_kind", "owner_key"])
    return pd.read_parquet(paths.row_ownership_path)


def write_anchor_membership(paths: StrictStatePaths, frame: pd.DataFrame) -> None:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(paths.anchor_membership_path, index=False)


def read_anchor_membership(paths: StrictStatePaths) -> pd.DataFrame:
    if not paths.anchor_membership_path.exists():
        return pd.DataFrame(columns=["anchor_kind", "anchor_key", "employee_ids", "entity_id"])
    return pd.read_parquet(paths.anchor_membership_path)
