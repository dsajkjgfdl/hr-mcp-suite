from __future__ import annotations

from .config import resolve_settings
from .service import GraphRAGQAService

try:
    from fastmcp import FastMCP
    _FASTMCP_IMPORT_ERROR: ImportError | None = None
except ImportError as exc:  # pragma: no cover
    _FASTMCP_IMPORT_ERROR = exc

    class FastMCP:  # type: ignore[override]
        def __init__(self, name: str) -> None:
            self.name = name
            self.tools: dict[str, object] = {}

        def tool(self, name: str | None = None):
            def decorator(func):
                self.tools[name or func.__name__] = func
                return func

            return decorator

        def run(self, **_: object) -> None:
            raise RuntimeError(
                "fastmcp is required to run the MCP server; install the 'fastmcp' package."
            ) from _FASTMCP_IMPORT_ERROR


def build_service() -> GraphRAGQAService:
    return GraphRAGQAService.from_settings(resolve_settings())


def build_server() -> FastMCP:
    service = build_service()
    mcp = FastMCP("hr-graphrag-qa")
    mcp.tool(name="answer_question")(service.answer_question_sync)
    mcp.tool(name="query_basic")(service.query_basic_sync)
    mcp.tool(name="query_local")(service.query_local_sync)
    mcp.tool(name="query_global")(service.query_global_sync)
    mcp.tool(name="query_drift")(service.query_drift_sync)
    return mcp


def main() -> None:
    server = build_server()
    server.run(transport="stdio", show_banner=False, log_level="error")
