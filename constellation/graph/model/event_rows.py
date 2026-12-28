"""Reading the append-only `graph_events` history."""

from __future__ import annotations

from datetime import datetime

from constellation.graph.model.models import GraphEvent
from constellation.graph.model.store_connection import GraphConnection


class EventRows(GraphConnection):
    def last_event_seq(self) -> int:
        with self.connect() as conn:
            return conn.execute("SELECT COALESCE(MAX(seq), 0) AS n FROM graph_events").fetchone()["n"]

    def events(self, *, target_id: str | None = None, since: datetime | None = None,
               after_seq: int | None = None, limit: int = 1000) -> list[GraphEvent]:
        where, params = [], []
        if after_seq is not None:
            where.append("seq > %s")
            params.append(after_seq)
        if target_id is not None:
            where.append("target_id = %s")
            params.append(target_id)
        if since is not None:
            where.append("at >= %s")
            params.append(since)
        sql = "SELECT * FROM graph_events" + (f" WHERE {' AND '.join(where)}" if where else "")
        with self.connect() as conn:
            rows = conn.execute(sql + " ORDER BY seq LIMIT %s", (*params, limit)).fetchall()
        return [GraphEvent(**r) for r in rows]
