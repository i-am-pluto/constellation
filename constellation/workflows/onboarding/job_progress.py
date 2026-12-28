"""Bookkeeping of one onboarding job: its layer steps, their events and the job's final status."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from constellation.shared.redaction import scrub
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import EventType, Job, Step


def now() -> datetime:
    return datetime.now(timezone.utc)


def one_line(text: str) -> str:
    """An error as a short redacted line, fit for an event or a step."""
    return scrub(" ".join(str(text).split()))[:300]


class JobProgress:
    """Writes what the layers of a job do to the job row, the event log and the graph-change recorder."""

    def __init__(self, jobs: JobStore, events: Any, recorder: Any) -> None:
        self.jobs, self.events, self.recorder = jobs, events, recorder

    def emit(self, job_id: str, type_: EventType, payload: dict[str, Any]) -> None:
        if self.events is not None:
            self.events.append(job_id, type_, payload)

    def mark_graph_start(self, job_id: str) -> None:
        """Graph history before this point is not reported as this run's changes."""
        if self.recorder is not None and hasattr(self.recorder, "mark"):
            self.recorder.mark(job_id)

    def record_graph_changes(self, job_id: str) -> None:
        if self.recorder is not None:
            self.recorder.poll(job_id)

    def step(self, job: Job, name: str) -> Step:
        return next(s for s in job.steps if s.name == name)

    def begin(self, job: Job, name: str) -> Step:
        s = self.step(job, name)
        s.status, s.started_at, s.finished_at, s.error, s.error_code = "running", now(), None, None, None
        self.jobs.save_progress(job)
        self.emit(job.id, EventType.LAYER, {"name": name, "status": "running", "counts": {}})
        return s

    def end(self, job: Job, s: Step, status: str, counts: dict[str, Any] | None = None,
            error: str | None = None, error_code: str | None = None) -> None:
        s.status, s.finished_at, s.error, s.error_code = status, now(), error, error_code
        s.counts = {**s.counts, **(counts or {})}
        self.jobs.save_progress(job)
        self.emit(job.id, EventType.LAYER, {"name": s.name, "status": status, "counts": s.counts})
        if status == "failed":
            self.emit(job.id, EventType.ERROR, {"code": f"{s.name}_failed", "message": one_line(error or "failed")})

    def finish(self, job: Job, status: str, error: str | None) -> None:
        job.status, job.error = status, error
        self.jobs.save_progress(job)
        try:
            self.jobs.set_status(job.id, status, error=error)
        except ValueError:  # the job was moved elsewhere (for example interrupted); keep that state
            pass


def final_status(job: Job) -> str:
    steps = job.steps
    if all(s.status == "succeeded" for s in steps):
        return "completed"
    scan = next(s for s in steps if s.name == "layer1_scan")
    imported = sum(int(scan.counts.get(k) or 0) for k in ("nodes", "edges", "code_facts"))
    if scan.status == "failed" and imported == 0:
        return "failed"
    return "partial" if any(s.status == "succeeded" for s in steps) else "failed"


def failure_summary(job: Job) -> str | None:
    parts = []
    for s in job.steps:
        if s.status in ("failed", "skipped"):
            parts.append(f"{s.name} {s.status}: {s.error}" if s.error else f"{s.name} {s.status}")
    return "; ".join(parts) or None
