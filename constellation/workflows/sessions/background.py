"""Running a job or a chat turn in a task that outlives its request."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from constellation.workflows.sessions.jobs import JobStore

log = logging.getLogger(__name__)


def _mark_crashed(jobs: JobStore, job_id: str, exc: Exception) -> None:
    """A crashed chat turn goes back to idle with an error event; any other job fails."""
    try:
        job = jobs.get(job_id)
        if job is None or job.status not in ("queued", "running"):
            return
        message = f"{type(exc).__name__}: {exc}"
        if job.kind != "chat":
            jobs.set_status(job_id, "failed", error=message)
            return
        jobs.set_status(job_id, "idle")
        if jobs.events is not None:
            jobs.events.append(job_id, "error", {"code": "turn_failed", "message": message})
    except Exception:
        log.exception("could not mark session %s failed", job_id)


def spawn_session_task(app: Any, job_id: str, jobs: JobStore, coro_fn) -> asyncio.Task:
    """Run in a background task that outlives the request; a strong reference is kept on app.state."""
    tasks: set[asyncio.Task] = getattr(app.state, "session_tasks", None) or set()
    app.state.session_tasks = tasks

    async def guarded() -> None:
        try:
            await coro_fn(job_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the orchestrator handles its own errors; this is the last resort
            log.exception("session %s crashed", job_id)
            _mark_crashed(jobs, job_id, exc)

    task = asyncio.get_running_loop().create_task(guarded())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task
