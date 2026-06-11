from __future__ import annotations

from dataclasses import dataclass, field
from queue import Queue
from threading import Event, Thread
from typing import Any

from .history import LatestQueryStore


@dataclass(slots=True)
class ActiveQueryState:
    question: str
    mode: str
    cancel_event: Event = field(default_factory=Event)
    result_queue: Queue[Any] = field(default_factory=Queue)
    worker: Thread | None = None


@dataclass(slots=True)
class LabSessionState:
    latest_store: LatestQueryStore = field(default_factory=LatestQueryStore)
    active_query: ActiveQueryState | None = None
