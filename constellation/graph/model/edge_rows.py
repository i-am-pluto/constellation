"""SQL for the `edges` table."""

from __future__ import annotations

from psycopg.types.json import Jsonb

from constellation.graph.model.models import Edge
from constellation.graph.model.store_connection import GraphConnection, dump_fact, infer_action


class EdgeRows(GraphConnection):
    def put_edge(self, edge: Edge, *, actor: str, action: str | None = None,
                 record_event: bool = True) -> Edge:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM edges WHERE id=%s FOR UPDATE", (edge.id,)).fetchone()
            before = dump_fact(Edge(**row)) if row else None
            conn.execute(
                "INSERT INTO edges (id,type,src,dst,props,confidence,source,last_verified_at,locked,tombstoned,"
                "connection_info) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " ON CONFLICT (id) DO UPDATE SET props=EXCLUDED.props, confidence=EXCLUDED.confidence,"
                " source=EXCLUDED.source, last_verified_at=EXCLUDED.last_verified_at,"
                " locked=EXCLUDED.locked, tombstoned=EXCLUDED.tombstoned, connection_info=EXCLUDED.connection_info",
                (edge.id, edge.type, edge.src, edge.dst, Jsonb(edge.props), edge.confidence,
                 edge.source, edge.last_verified_at, edge.locked, edge.tombstoned, edge.connection_info),
            )
            after = dump_fact(edge)
            if record_event:
                self._record_event(conn, actor=actor, action=action or infer_action(before, after),
                            kind="edge", target_id=edge.id, before=before, after=after)
        return edge

    def get_edge(self, edge_id: str, *, include_tombstoned: bool = False) -> Edge | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM edges WHERE id=%s" + ("" if include_tombstoned else " AND NOT tombstoned"),
                (edge_id,),
            ).fetchone()
        return Edge(**row) if row else None

    def list_edges(self, *, type: str | None = None, src: str | None = None, dst: str | None = None,
                   min_conf: float = 0.0, include_tombstoned: bool = False, limit: int = 1000,
                   offset: int = 0) -> list[Edge]:
        where, params = ["confidence >= %s"], [min_conf]
        for col, val in (("type", str(type) if type else None), ("src", src), ("dst", dst)):
            if val is not None:
                where.append(f"{col} = %s")
                params.append(val)
        if not include_tombstoned:
            where.append("NOT tombstoned")
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM edges WHERE {' AND '.join(where)} ORDER BY id LIMIT %s OFFSET %s",
                (*params, limit, offset),
            ).fetchall()
        return [Edge(**r) for r in rows]
