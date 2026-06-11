from __future__ import annotations

import inspect
import json
import logging
import os
import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar, cast

from text2cypher.adapters.mcp.human_trace import write_human_trace

F = TypeVar("F", bound=Callable[..., Any])

FALSE_ENV_VALUES = {"0", "false", "no", "off"}
CHINA_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")

_logger = logging.getLogger(__name__)


def project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def china_now() -> datetime:
    return datetime.now(CHINA_TZ)


def default_log_path(filename: str) -> Path:
    return project_root() / "logs" / china_now().strftime("%Y-%m-%d") / filename


class ChinaTimeFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, CHINA_TZ)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.isoformat(timespec="seconds")


def is_enabled() -> bool:
    raw = os.getenv("TEXT2CYPHER_MCP_CALL_LOG_ENABLED")
    if raw is None:
        return True
    return raw.strip().lower() not in FALSE_ENV_VALUES


def resolve_log_path() -> Path:
    raw = os.getenv("TEXT2CYPHER_MCP_CALL_LOG_PATH")
    if not raw:
        return default_log_path("mcp_calls.jsonl")

    path = Path(raw).expanduser()
    if not path.is_absolute():
        return project_root() / path
    return path


def _resolve_app_log_path() -> Path:
    raw = os.getenv("TEXT2CYPHER_LOG_PATH")
    if not raw:
        return default_log_path("text2cypher.log")

    path = Path(raw).expanduser()
    if not path.is_absolute():
        return project_root() / path
    return path


def setup_logging() -> None:
    log_path = _resolve_app_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger("text2cypher")
    root_logger.setLevel(logging.DEBUG)

    log_file = open(str(log_path), "a", encoding="utf-8", buffering=1)
    file_handler = logging.StreamHandler(log_file)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        ChinaTimeFormatter(
            "%(asctime)s [%(levelname)-5s] %(name)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(logging.WARNING)
    stream_handler.setFormatter(
        ChinaTimeFormatter(
            "%(asctime)s [%(levelname)-5s] %(name)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(stream_handler)


def to_jsonable(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        value = dump()

    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def bind_input(func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    signature = inspect.signature(func)
    bound = signature.bind(*args, **kwargs)
    bound.apply_defaults()
    return {name: to_jsonable(value) for name, value in bound.arguments.items()}


def write_event(event: dict[str, Any]) -> None:
    if not is_enabled():
        return

    try:
        log_path = resolve_log_path()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    except Exception:
        _logger.warning("Failed to write text2cypher MCP call log", exc_info=True)


def write_traces(event: dict[str, Any]) -> None:
    write_event(event)
    write_human_trace(event)


def build_base_event(tool_name: str, func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    return {
        "timestamp": china_now().isoformat(),
        "call_id": str(uuid.uuid4()),
        "tool": tool_name,
        "input": bind_input(func, args, kwargs),
    }


def elapsed_ms(started_at: float) -> float:
    return round((time.perf_counter() - started_at) * 1000, 3)


def log_mcp_tool_call(
    tool_name: str,
    func: F,
    *,
    output_sanitizer: Callable[[Any], Any] | None = None,
) -> F:
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        started_at = time.perf_counter()
        event = build_base_event(tool_name, func, args, kwargs)

        try:
            output = func(*args, **kwargs)
        except Exception as exc:
            event.update(
                {
                    "status": "error",
                    "duration_ms": elapsed_ms(started_at),
                    "error": {
                        "type": exc.__class__.__name__,
                        "message": str(exc),
                    },
                }
            )
            write_traces(event)
            raise

        logged_output = output_sanitizer(output) if output_sanitizer is not None else output
        event.update(
            {
                "status": "ok",
                "duration_ms": elapsed_ms(started_at),
                "output": to_jsonable(logged_output),
            }
        )
        write_traces(event)
        return output

    wrapper.__signature__ = inspect.signature(func)  # type: ignore[attr-defined]
    return cast(F, wrapper)
