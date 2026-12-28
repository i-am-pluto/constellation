"""SQL for the `nodes` table: insert, change, put, read and search."""

from __future__ import annotations

from collections.abc import Callable

from psycopg.types.json import Jsonb

from constellation.graph.model.models import Node
from constellation.graph.model.store_connection import GraphConnection, dump_fact, infer_action


class NodeRows(GraphConnection):
    def insert_node(self, node: Node, *, actor: str) -> bool:
        """Create the node only if its id is free (safe against a concurrent creator); False when it was not."""
        with self.connect() as conn:
            row = conn.execute(
                "INSERT INTO nodes (id,type,name,props,confidence,source,last_verified_at,locked,tombstoned)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id",
                (node.id, node.type, node.name, Jsonb(node.props), node.confidence, node.source,
                 node.last_verified_at, node.locked, node.tombstoned),
            ).fetchone()
            if row is None:
                return False
            self._record_event(conn, actor=actor, action="create", kind="node", target_id=node.id,
                        before=None, after=dump_fact(node))
        return True

    def change_node(self, node_id: str, change: Callable[[Node], Node], *, actor: str) -> Node | None:
        """Read, change and write a live node's props and verification time under a row lock. `change` may
        raise, which writes nothing. None when there is no such node."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id=%s AND NOT tombstoned FOR UPDATE",
                               (node_id,)).fetchone()
            if row is None:
                return None
            before = Node(**row)
            after = change(before)
            conn.execute("UPDATE nodes SET props=%s, last_verified_at=%s WHERE id=%s",
                         (Jsonb(after.props), after.last_verified_at, node_id))
            self._record_event(conn, actor=actor, action="update", kind="node", target_id=node_id,
                        before=dump_fact(before), after=dump_fact(after))
        return after

    def put_node(self, node: Node, *, actor: str, action: str | None = None,
                 record_event: bool = True) -> Node:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id=%s FOR UPDATE", (node.id,)).fetchone()
            before = dump_fact(Node(**row)) if row else None
            conn.execute(
                "INSERT INTO nodes (id,type,name,props,confidence,source,last_verified_at,locked,tombstoned)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " ON CONFLICT (id) DO UPDATE SET type=EXCLUDED.type, name=EXCLUDED.name,"
                " props=EXCLUDED.props, confidence=EXCLUDED.confidence, source=EXCLUDED.source,"
                " last_verified_at=EXCLUDED.last_verified_at, locked=EXCLUDED.locked,"
                " tombstoned=EXCLUDED.tombstoned",
                (node.id, node.type, node.name, Jsonb(node.props), node.confidence, node.source,
                 node.last_verified_at, node.locked, node.tombstoned),
            )
            after = dump_fact(node)
            if record_event:
                self._record_event(conn, actor=actor, action=action or infer_action(before, after),
                            kind="node", target_id=node.id, before=before, after=after)
        return node

    def get_node(self, node_id: str, *, include_tombstoned: bool = False) -> Node | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM nodes WHERE id=%s" + ("" if include_tombstoned else " AND NOT tombstoned"),
                (node_id,),
            ).fetchone()
        return Node(**row) if row else None

    def list_nodes(self, *, type: str | None = None, min_conf: float = 0.0,
                   include_tombstoned: bool = False, limit: int = 1000, offset: int = 0) -> list[Node]:
        where, params = ["confidence >= %s"], [min_conf]
        if type is not None:
            where.append("type = %s")
            params.append(str(type))
        if not include_tombstoned:
            where.append("NOT tombstoned")
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM nodes WHERE {' AND '.join(where)} ORDER BY id LIMIT %s OFFSET %s",
                (*params, limit, offset),
            ).fetchall()
        return [Node(**r) for r in rows]

    def search_nodes(self, query: str, *, type: str | None = None, limit: int = 25) -> list[Node]:
        """Live nodes whose name or id contains `query` (case-insensitive), best matches first.

        Ranking: an exact or prefix match on the name first, then trigram similarity. The `ILIKE` filter is
        served by the trigram indexes on lower(name) and lower(id), so this does not scan the whole table.
        """
        needle = query.strip().lower()
        if not needle:
            return []
        escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")  # LIKE wildcards
        pattern = "%" + escaped + "%"
        type_filter, params = ("", []) if type is None else (" AND type = %s", [str(type)])
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM nodes WHERE NOT tombstoned AND (lower(name) LIKE %s OR lower(id) LIKE %s)"
                + type_filter
                + " ORDER BY (lower(name) = %s) DESC, (lower(name) LIKE %s) DESC,"
                  " similarity(lower(name), %s) DESC, id LIMIT %s",
                (pattern, pattern, *params, needle, escaped + "%", needle, limit),
            ).fetchall()
        return [Node(**r) for r in rows]
