import builtins
import importlib

import pytest

import graphrag_mcp.server as server_module
from graphrag_mcp.server import build_server, main


def test_build_server_registers_answer_question_and_direct_query_tools(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class FakeMCP:
        def __init__(self, name: str) -> None:
            self.name = name
            self.tools = {}

        def tool(self, name=None):
            def decorator(func):
                self.tools[name or func.__name__] = func
                return func
            return decorator

    class FakeService:
        def answer_question_sync(self, question: str):
            calls.append(("auto", question))
            return {"question": question}

        def query_basic_sync(self, question: str):
            calls.append(("basic", question))
            return {"question": question, "strategy": "basic"}

        def query_local_sync(self, question: str):
            calls.append(("local", question))
            return {"question": question, "strategy": "local"}

        def query_global_sync(self, question: str):
            calls.append(("global", question))
            return {"question": question, "strategy": "global"}

        def query_drift_sync(self, question: str):
            calls.append(("drift", question))
            return {"question": question, "strategy": "drift"}

    monkeypatch.setattr("graphrag_mcp.server.FastMCP", FakeMCP)
    monkeypatch.setattr("graphrag_mcp.server.build_service", lambda: FakeService())

    server = build_server()

    assert server.name == "hr-graphrag-qa"
    assert sorted(server.tools) == [
        "answer_question",
        "query_basic",
        "query_drift",
        "query_global",
        "query_local",
    ]
    assert server.tools["answer_question"]("Where is payroll?") == {"question": "Where is payroll?"}
    assert server.tools["query_basic"]("Where is payroll?") == {"question": "Where is payroll?", "strategy": "basic"}
    assert server.tools["query_local"]("Where is payroll?") == {"question": "Where is payroll?", "strategy": "local"}
    assert server.tools["query_global"]("Where is payroll?") == {"question": "Where is payroll?", "strategy": "global"}
    assert server.tools["query_drift"]("Where is payroll?") == {"question": "Where is payroll?", "strategy": "drift"}
    assert calls == [
        ("auto", "Where is payroll?"),
        ("basic", "Where is payroll?"),
        ("local", "Where is payroll?"),
        ("global", "Where is payroll?"),
        ("drift", "Where is payroll?"),
    ]


def test_main_fails_explicitly_when_fastmcp_is_unavailable(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "fastmcp":
            raise ImportError("No module named 'fastmcp'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    reloaded = importlib.reload(server_module)

    class FakeService:
        def answer_question_sync(self, question: str):
            return {"question": question}

        def query_basic_sync(self, question: str):
            return {"question": question, "strategy": "basic"}

        def query_local_sync(self, question: str):
            return {"question": question, "strategy": "local"}

        def query_global_sync(self, question: str):
            return {"question": question, "strategy": "global"}

        def query_drift_sync(self, question: str):
            return {"question": question, "strategy": "drift"}

    monkeypatch.setattr(reloaded, "build_service", lambda: FakeService())

    with pytest.raises(RuntimeError, match="fastmcp is required to run the MCP server"):
        reloaded.main()

    importlib.reload(reloaded)


def test_main_runs_stdio_server_without_banner(monkeypatch) -> None:
    captured = {}

    class FakeServer:
        def run(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("graphrag_mcp.server.build_server", lambda: FakeServer())

    main()

    assert captured == {"transport": "stdio", "show_banner": False, "log_level": "error"}
