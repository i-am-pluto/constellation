"""GraphRecorder: turns new rows of the append-only `graph_events` table into `graph_change` session events."""

from __future__ import annotations

import threading
from typing import Any

import psycopg
from psycopg.rows import dict_row

from constellation.sessions.models import EventType

_ACTIONS = {"create": "upsert", "update": "upsert"}  # other graph actions pass through unchanged
BATCH = 1000


class GraphRecorder:
    """Per-job cursor into `graph_events`. Call `mark(job_id)` when a run starts so earlier history is not
    replayed; `poll(job_id)` then appends one `graph_change` event per new node/edge row (code facts are
    not reported) and returns how many were appended. The graph service is not touched."""

    def __init__(self, database_url: str, events: Any) -> None:
        self.database_url, self.events = database_url, events
        self._cursors: dict[str, int] = {}
        self._lock = threading.Lock()

    def _conn(self):
        return psycopg.connect(self.database_url, autocommit=True, row_factory=dict_row)

    def mark(self, job_id: str) -> int:
        """Set the job's cursor to the current end of `graph_events`."""
        with self._conn() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) AS n FROM graph_events").fetchone()["n"]
        with self._lock:
            self._cursors[job_id] = seq
        return seq

    def poll(self, job_id: str) -> int:
        n = 0
        with self._lock:  # one poller at a time keeps the cursor and the event order consistent
            while True:
                cursor = self._cursors.get(job_id, 0)
                with self._conn() as c:
                    rows = c.execute("SELECT seq, actor, action, target_kind, target_id, before, after"
                                     " FROM graph_events WHERE seq > %s ORDER BY seq LIMIT %s",
                                     (cursor, BATCH)).fetchall()
                for r in rows:
                    if r["target_kind"] in ("node", "edge"):
                        snap = r["after"] or r["before"] or {}
                        conf = snap.get("confidence", 1.0)
                        self.events.append(job_id, EventType.GRAPH_CHANGE, {
                            "action": _ACTIONS.get(r["action"], r["action"]), "target_kind": r["target_kind"],
                            "target_id": r["target_id"], "source": r["actor"],
                            "confidence": min(1.0, max(0.0, float(conf)))})
                        n += 1
                    self._cursors[job_id] = r["seq"]
                if len(rows) < BATCH:
                    return n
