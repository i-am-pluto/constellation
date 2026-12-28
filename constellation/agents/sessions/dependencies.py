"""The event log, job store and transcript reader that routes and pages share."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, HTTPException, Request

from constellation.shared.config import get_settings
from constellation.harness.runtime.transcripts import list_transcript
from constellation.agents.sessions.jobs import JobStore
from constellation.agents.sessions.store import PostgresEventLog


def _require_database_url() -> str:
    url = get_settings().database_url
    if not url:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return url


def get_event_log(request: Request) -> Any:
    """The app's event log; built from DATABASE_URL when the app was created without a database."""
    log = getattr(request.app.state, "event_log", None)
    if log is not None:
        return log
    log = PostgresEventLog(_require_database_url())
    request.app.state.event_log = log
    return log


def get_session_jobs(request: Request, events: Any = Depends(get_event_log)) -> JobStore:
    """The app's job store, with the shared event log attached."""
    jobs = getattr(request.app.state, "jobs", None)
    if jobs is not None:
        return jobs
    jobs = JobStore(_require_database_url(), events=events)
    request.app.state.jobs = jobs
    return jobs

TranscriptReader = Callable[[str], list[dict[str, Any]]]


def get_page_jobs() -> JobStore | None:
    """Job store with an event log; None when no database is configured. Tests override this."""
    url = get_settings().database_url
    if not url:
        return None
    return JobStore(url, events=PostgresEventLog(url))


def get_transcript_reader() -> TranscriptReader | None:
    """Reads run transcript rows (same data as GET /api/agents/runs/{id}/transcript). Tests override this."""
    url = get_settings().database_url
    return (lambda run_id: list_transcript(url, run_id)) if url else None
