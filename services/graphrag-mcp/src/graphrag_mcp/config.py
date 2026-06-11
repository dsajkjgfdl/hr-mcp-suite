from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServerSettings:
    dataset_root: Path
    settings_path: Path
    output_dir: Path
    entities_path: Path
    query_timeout_seconds: float = 90.0
    global_primary_timeout_seconds: float = 120.0
    global_fallback_timeout_seconds: float = 45.0
    global_total_timeout_seconds: float = 180.0


def _is_missing_env_value(key: str) -> bool:
    value = os.getenv(key)
    return value is None or value.strip() == "" or value.strip().startswith("$")


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values

    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'").strip()
        if key:
            values[key] = value
    return values


def _positive_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be greater than zero")
    return value


def _apply_env_defaults(settings: ServerSettings) -> None:
    for key, value in _read_env_file(settings.dataset_root / ".env").items():
        if _is_missing_env_value(key):
            os.environ[key] = value

    if _is_missing_env_value("ALIBABA_API_KEY") and not _is_missing_env_value("DASHSCOPE_API_KEY"):
        os.environ["ALIBABA_API_KEY"] = os.environ["DASHSCOPE_API_KEY"]


def resolve_settings() -> ServerSettings:
    dataset_raw = os.getenv("GRAPHRAG_DATA_ROOT")
    if not dataset_raw:
        raise RuntimeError("GRAPHRAG_DATA_ROOT is required")

    dataset_root = Path(dataset_raw).expanduser().resolve()
    settings_path = (dataset_root / "settings.yaml").resolve()
    output_dir = (dataset_root / "output").resolve()
    entities_path = (output_dir / "entities.parquet").resolve()

    if not dataset_root.is_dir():
        raise RuntimeError(f"GraphRAG data root must be a directory: {dataset_root}")
    if not settings_path.is_file():
        raise RuntimeError(f"GraphRAG settings.yaml must be a file: {settings_path}")
    if not output_dir.is_dir():
        raise RuntimeError(f"GraphRAG output directory must be a directory: {output_dir}")
    if not entities_path.is_file():
        raise RuntimeError(f"GraphRAG entities parquet must be a file: {entities_path}")

    return ServerSettings(
        dataset_root=dataset_root,
        settings_path=settings_path,
        output_dir=output_dir,
        entities_path=entities_path,
        query_timeout_seconds=_positive_float_env("GRAPHRAG_QUERY_TIMEOUT_SECONDS", 90.0),
        global_primary_timeout_seconds=_positive_float_env("GRAPHRAG_GLOBAL_PRIMARY_TIMEOUT_SECONDS", 120.0),
        global_fallback_timeout_seconds=_positive_float_env("GRAPHRAG_GLOBAL_FALLBACK_TIMEOUT_SECONDS", 45.0),
        global_total_timeout_seconds=_positive_float_env("GRAPHRAG_GLOBAL_TOTAL_TIMEOUT_SECONDS", 180.0),
    )


def apply_runtime_environment(settings: ServerSettings) -> None:
    os.environ.setdefault("GRAPHRAG_ROOT_DIR", str(settings.dataset_root))
    _apply_env_defaults(settings)
