import importlib
from pathlib import Path
import tomllib


SOURCE_TREE_PREFIX = str(Path("D:/python_project/graphrag-3.0.5/packages").resolve())


def test_pyproject_does_not_define_local_uv_sources() -> None:
    payload = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    uv_tool = payload.get("tool", {}).get("uv", {})

    assert "sources" not in uv_tool


def test_installed_graphrag_imports_do_not_resolve_to_source_tree() -> None:
    graphrag_module = importlib.import_module("graphrag")
    graphrag_storage_module = importlib.import_module("graphrag_storage")

    graphrag_origin = str(Path(graphrag_module.__file__).resolve())
    graphrag_storage_origin = str(Path(graphrag_storage_module.__file__).resolve())

    assert not graphrag_origin.startswith(SOURCE_TREE_PREFIX)
    assert not graphrag_storage_origin.startswith(SOURCE_TREE_PREFIX)
