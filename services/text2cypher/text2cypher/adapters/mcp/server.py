from __future__ import annotations

from text2cypher.adapters.mcp.tools import build_toolkit

try:
    from fastmcp import FastMCP
except Exception:  # pragma: no cover
    class FastMCP:  # type: ignore[override]
        def __init__(self, name: str) -> None:
            self.name = name
            self.tools: dict[str, object] = {}

        def tool(self, name: str | None = None):
            def decorator(func):
                self.tools[name or func.__name__] = func
                return func

            return decorator


def create_server(engine) -> FastMCP:
    toolkit = build_toolkit(engine)
    mcp = FastMCP("text2cypher")

    mcp.tool()(toolkit["prepare_schema"])
    mcp.tool()(toolkit["get_schema"])
    mcp.tool()(toolkit["resolve_terms"])
    mcp.tool()(toolkit["generate_cypher"])
    mcp.tool()(toolkit["validate_cypher"])
    mcp.tool()(toolkit["execute_cypher"])
    mcp.tool()(toolkit["answer_question"])
    if "query_employees" in toolkit:
        mcp.tool()(toolkit["query_employees"])

    return mcp
