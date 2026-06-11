from __future__ import annotations

import asyncio
from dataclasses import dataclass
from queue import Queue
from threading import Event, Thread
from typing import Any, Literal

from .query_service import QueryBackend, QueryMode, QueryResult, run_query_stream


@dataclass(slots=True)
class QueryStreamEvent:
    kind: Literal["chunk", "result", "error"]
    value: Any


def start_query_worker(
    *,
    backend: QueryBackend,
    mode: QueryMode,
    question: str,
    cancel_event: Event,
    result_queue: Queue[QueryStreamEvent],
) -> Thread:
    def _runner() -> None:
        try:
            result = asyncio.run(
                run_query_stream(
                    backend=backend,
                    mode=mode,
                    question=question,
                    cancel_event=cancel_event,
                    on_chunk=lambda chunk: result_queue.put(
                        QueryStreamEvent(kind="chunk", value=chunk)
                    ),
                )
            )
            result_queue.put(QueryStreamEvent(kind="result", value=result))
        except Exception as exc:  # pragma: no cover - surfaced in UI
            result_queue.put(QueryStreamEvent(kind="error", value=exc))

    worker = Thread(target=_runner, name="byog-query-worker", daemon=True)
    worker.start()
    return worker
