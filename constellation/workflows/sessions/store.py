"""Postgres event log for sessions (migration 007). See tasks/CONTRACTS.md section 8.1."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.shared.redaction import scrub_obj
from constellation.workflows.sessions.models import EventType, SessionEvent


class PostgresEventLog:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _conn(self):
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def append(self, job_id: str, type: EventType | str, payload: dict[str, Any]) -> SessionEvent:
        etype = EventType(type)
        clean = scrub_obj(payload)
        # validate before touching the database (raises on a bad type or payload)
        SessionEvent(seq=1, type=etype, payload=clean)
        with self._conn() as c:  # one transaction; commits on exit
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7310002))", (job_id,))
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM job_events WHERE job_id = %s",
                            (job_id,)).fetchone()["n"]
            row = c.execute(
                "INSERT INTO job_events (job_id, seq, type, payload) VALUES (%s,%s,%s,%s)"
                " RETURNING seq, type, payload, created_at", (job_id, seq, etype.value, Jsonb(clean))).fetchone()
        return SessionEvent(**row)

    def list_after(self, job_id: str, after: int = 0, limit: int | None = None) -> list[SessionEvent]:
        sql = "SELECT seq, type, payload, created_at FROM job_events WHERE job_id = %s AND seq > %s ORDER BY seq"
        args: list[Any] = [job_id, after]
        if limit is not None:
            sql += " LIMIT %s"
            args.append(limit)
        with self._conn() as c:
            return [SessionEvent(**r) for r in c.execute(sql, args).fetchall()]

    def last_seq(self, job_id: str) -> int:
        with self._conn() as c:
            return c.execute("SELECT COALESCE(MAX(seq), 0) AS n FROM job_events WHERE job_id = %s",
                             (job_id,)).fetchone()["n"]
