"""Session ports: the event log of a job or chat, and the recorder that turns graph writes into events."""

from __future__ import annotations

from typing import Any, Protocol

from constellation.workflows.sessions.models import EventType, SessionEvent


class EventLog(Protocol):
    def append(self, job_id: str, type: EventType | str, payload: dict[str, Any]) -> SessionEvent:
        """Scrub, validate and persist; assigns the next gapless seq (starts at 1) for the job."""

    def list_after(self, job_id: str, after: int = 0, limit: int | None = None) -> list[SessionEvent]:
        """Events with seq > after, ascending."""


class Recorder(Protocol):
    def poll(self, job_id: str) -> int:
        """Append graph_change events for graph_events rows past the job's cursor; return how many."""
