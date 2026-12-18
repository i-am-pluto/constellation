"""Jobs: onboarding runs (kind "onboard", three layers) and chats (kind "chat", idle between turns)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from constellation.sessions.models import EventType, JobStatus, can_move

LAYERS = ("layer1_scan", "layer2_infer", "layer3_questions")


class Step(BaseModel):
    name: str
    status: str = "pending"  # pending | running | succeeded | failed | skipped
    counts: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_code: str | None = None  # for example no_model_credentials
    started_at: datetime | None = None
    finished_at: datetime | None = None


class Job(BaseModel):
    id: str
    kind: str = "onboard"
    status: str  # queued | running | completed | partial | failed | interrupted; chats: idle | running
    subject_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    steps: list[Step] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class JobStore:
    def __init__(self, database_url: str, events: Any = None) -> None:
        self.database_url = database_url
        self.events = events  # optional EventLog; state changes append a `state` event

    def _conn(self):
        return psycopg.connect(self.database_url, autocommit=True, row_factory=dict_row)

    def create(self, *, kind: str, subject_id: str | None, params: dict[str, Any],
               layers: tuple[str, ...] = LAYERS, status: str = "queued") -> Job:
        job_id = uuid.uuid4().hex
        steps = [Step(name=n).model_dump(mode="json") for n in layers]
        with self._conn() as c:
            row = c.execute(
                "INSERT INTO jobs (id, kind, status, subject_id, params, steps) VALUES (%s,%s,%s,%s,%s,%s)"
                " RETURNING *", (job_id, kind, status, subject_id, Jsonb(params), Jsonb(steps))).fetchone()
        return _to_job(row)

    def get(self, job_id: str) -> Job | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
        return _to_job(row) if row else None

    def save(self, job: Job) -> None:
        with self._conn() as c:
            c.execute("UPDATE jobs SET status=%s, steps=%s, error=%s, updated_at=%s WHERE id=%s",
                      (job.status, Jsonb([s.model_dump(mode="json") for s in job.steps]), job.error,
                       datetime.now(timezone.utc), job.id))

    def set_status(self, job_id: str, status: str, error: str | None = None) -> Job:
        """Move a job to `status` (must be allowed by `can_move`) and append a `state` event."""
        new = JobStatus(status)
        with self._conn() as c:
            cur = c.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()
            if cur is None:
                raise KeyError(job_id)
            if not can_move(cur["status"], new):
                raise ValueError(f"job {job_id}: cannot move {cur['status']} -> {new.value}")
            row = c.execute(
                "UPDATE jobs SET status=%s, error=COALESCE(%s, error), updated_at=now()"
                " WHERE id=%s AND status=%s RETURNING *", (new.value, error, job_id, cur["status"])).fetchone()
            if row is None:
                raise ValueError(f"job {job_id}: status changed concurrently")
        if self.events is not None:
            self.events.append(job_id, EventType.STATE, {"status": new.value})
        return _to_job(row)

    def update_params(self, job_id: str, **changes: Any) -> None:
        with self._conn() as c:
            c.execute("UPDATE jobs SET params = params || %s, updated_at=now() WHERE id=%s", (Jsonb(changes), job_id))

    def sweep_interrupted(self) -> list[str]:
        """At startup, jobs left running by a dead process become interrupted, and chats go back to idle with
        an `interrupted` error so the page can say the last reply was lost. Returns the ids of all swept jobs."""
        with self._conn() as c:
            rows = c.execute(
                "UPDATE jobs SET status = CASE WHEN kind = 'chat' THEN 'idle' ELSE 'interrupted' END,"
                " updated_at=now() WHERE status = 'running' RETURNING id, status").fetchall()
        if self.events is not None:
            for r in rows:
                self.events.append(r["id"], EventType.STATE, {"status": r["status"]})
                if r["status"] == "idle":
                    self.events.append(r["id"], EventType.ERROR, {
                        "code": "interrupted", "message": "The server restarted during this turn; send it again."})
        return [r["id"] for r in rows]

    def list(self, application_id: str | None = None, limit: int = 50, kind: str | None = None) -> list[Job]:
        where, args = [], []
        if application_id is not None:
            where.append("subject_id = %s")
            args.append(application_id)
        if kind is not None:
            where.append("kind = %s")
            args.append(kind)
        sql = "SELECT * FROM jobs" + (" WHERE " + " AND ".join(where) if where else "")
        with self._conn() as c:
            rows = c.execute(sql + " ORDER BY created_at DESC, id DESC LIMIT %s", [*args, limit]).fetchall()
        return [_to_job(r) for r in rows]


def _to_job(r: dict[str, Any]) -> Job:
    return Job(id=r["id"], kind=r["kind"], status=r["status"], subject_id=r["subject_id"], params=r["params"],
               steps=[Step(**s) for s in r["steps"]], error=r["error"], created_at=r["created_at"],
               updated_at=r["updated_at"])
