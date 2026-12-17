"""Session ports (T90): signatures only. Implementations: T92 (store, broker), T98 (recorder)."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from constellation.sessions.models import AskAnswer, EventType, SessionEvent


class EventLog(Protocol):
    def append(self, job_id: str, type: EventType | str, payload: dict[str, Any]) -> SessionEvent:
        """Scrub, validate and persist; assigns the next gapless seq (starts at 1) for the job."""

    def list_after(self, job_id: str, after: int = 0, limit: int | None = None) -> list[SessionEvent]:
        """Events with seq > after, ascending."""


class SessionBroker(Protocol):
    def register(self, question_id: str) -> "asyncio.Future[AskAnswer]":
        """Create the future the ask_user tool awaits."""

    def resolve(self, question_id: str, answer: AskAnswer) -> bool:
        """Complete the future; False if none is pending (for example after a restart)."""

    def pending(self, job_id: str | None = None) -> list[str]:
        """Question ids currently awaited."""


class Recorder(Protocol):
    def poll(self, job_id: str) -> int:
        """Append graph_change events for graph_events rows past the job's cursor; return how many."""
