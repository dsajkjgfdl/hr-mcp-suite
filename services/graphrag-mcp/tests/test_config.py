import os
from pathlib import Path
import sys

import pytest

from graphrag_mcp.config import ServerSettings, apply_runtime_environment, resolve_settings


@pytest.fixture
def assert_sys_path_restored() -> None:
    original_sys_path = sys.path.copy()
    yield
    assert sys.path == original_sys_path


def _create_data_root(tmp_path: Path) -> Path:
    data_root = tmp_path / "hr_agent"
    (data_root / "output").mkdir(parents=True)
    (data_root / "settings.yaml").write_text("input:\n  type: text\n", encoding="utf-8")
    (data_root / "output" / "entities.parquet").write_bytes(b"PAR1")
    return data_root


def test_resolve_settings_requires_data_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GRAPHRAG_DATA_ROOT", raising=False)
    with pytest.raises(RuntimeError, match="GRAPHRAG_DATA_ROOT"):
        resolve_settings()


def test_resolve_settings_reads_paths_from_data_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root = _create_data_root(tmp_path)

    monkeypatch.setenv("GRAPHRAG_DATA_ROOT", str(data_root))
    settings = resolve_settings()

    assert settings.dataset_root == data_root.resolve()
    assert settings.settings_path == (data_root / "settings.yaml").resolve()
    assert settings.output_dir == (data_root / "output").resolve()
    assert settings.entities_path == (data_root / "output" / "entities.parquet").resolve()


def test_resolve_settings_reads_query_timeouts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root = _create_data_root(tmp_path)
    monkeypatch.setenv("GRAPHRAG_DATA_ROOT", str(data_root))
    monkeypatch.setenv("GRAPHRAG_QUERY_TIMEOUT_SECONDS", "90")
    monkeypatch.setenv("GRAPHRAG_GLOBAL_PRIMARY_TIMEOUT_SECONDS", "120")
    monkeypatch.setenv("GRAPHRAG_GLOBAL_FALLBACK_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("GRAPHRAG_GLOBAL_TOTAL_TIMEOUT_SECONDS", "180")

    settings = resolve_settings()

    assert settings.query_timeout_seconds == 90
    assert settings.global_primary_timeout_seconds == 120
    assert settings.global_fallback_timeout_seconds == 45
    assert settings.global_total_timeout_seconds == 180


def test_resolve_settings_requires_settings_yaml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root = tmp_path / "hr_agent"
    (data_root / "output").mkdir(parents=True)
    (data_root / "output" / "entities.parquet").write_bytes(b"PAR1")

    monkeypatch.setenv("GRAPHRAG_DATA_ROOT", str(data_root))

    with pytest.raises(RuntimeError, match="settings.yaml"):
        resolve_settings()


def test_apply_runtime_environment_sets_root_dir_without_touching_sys_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, assert_sys_path_restored: None
) -> None:
    data_root = _create_data_root(tmp_path)
    settings = ServerSettings(
        dataset_root=data_root.resolve(),
        settings_path=(data_root / "settings.yaml").resolve(),
        output_dir=(data_root / "output").resolve(),
        entities_path=(data_root / "output" / "entities.parquet").resolve(),
    )
    monkeypatch.delenv("GRAPHRAG_ROOT_DIR", raising=False)

    apply_runtime_environment(settings)

    assert Path(os.environ["GRAPHRAG_ROOT_DIR"]).resolve() == data_root.resolve()


def test_apply_runtime_environment_loads_dataset_env_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, assert_sys_path_restored: None
) -> None:
    data_root = _create_data_root(tmp_path)
    (data_root / ".env").write_text("DASHSCOPE_API_KEY=dashscope-secret\n", encoding="utf-8")

    monkeypatch.setenv("GRAPHRAG_DATA_ROOT", str(data_root))
    monkeypatch.delenv("ALIBABA_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    settings = resolve_settings()

    apply_runtime_environment(settings)

    assert os.environ["ALIBABA_API_KEY"] == "dashscope-secret"
