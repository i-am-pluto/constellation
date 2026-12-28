"""Postgres persistence for the graph. SQL only: the merge rules live in service.py.

Every write also appends a graph_events row in the same transaction, so the history of a fact is complete.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.graph.models import (
    CodeFact,
    Edge,
    EdgeTypeInfo,
    GraphEvent,
    Node,
    Subgraph,
    TypeRegistry,
)

_META = ("confidence", "source", "last_verified_at", "locked", "tombstoned")


def code_fact_id(repo_id: str, kind: str, key: str) -> str:
    return f"{repo_id}|{kind}|{key}"


def _dump(model: Any) -> dict[str, Any]:
    return json.loads(model.model_dump_json())


def _infer_action(before: dict | None, after: dict) -> str:
    if before is None:
        return "create"
    if after["tombstoned"] and not before["tombstoned"]:
        return "tombstone"
    if before["tombstoned"] and not after["tombstoned"]:
        return "restore"
    if after["locked"] and not before["locked"]:
        return "lock"
    return "update"


class PostgresGraphStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    # ------------------------------------------------------------ plumbing

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection]:
        """One transaction per `with` block (commit on success, rollback on error)."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            yield conn

    @staticmethod
    def _event(conn: psycopg.Connection, *, actor: str, action: str, kind: str, target_id: str,
               before: dict | None, after: dict | None) -> None:
        conn.execute(
            "INSERT INTO graph_events (actor, action, target_kind, target_id, before, after)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            (actor, action, kind, target_id,
             Jsonb(before) if before is not None else None, Jsonb(after) if after is not None else None),
        )

    # ------------------------------------------------------------ nodes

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
            self._event(conn, actor=actor, action="create", kind="node", target_id=node.id,
                        before=None, after=_dump(node))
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
            self._event(conn, actor=actor, action="update", kind="node", target_id=node_id,
                        before=_dump(before), after=_dump(after))
        return after

    def put_node(self, node: Node, *, actor: str, action: str | None = None,
                 record_event: bool = True) -> Node:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id=%s FOR UPDATE", (node.id,)).fetchone()
            before = _dump(Node(**row)) if row else None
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
            after = _dump(node)
            if record_event:
                self._event(conn, actor=actor, action=action or _infer_action(before, after),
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

    # ------------------------------------------------------------ edges

    def put_edge(self, edge: Edge, *, actor: str, action: str | None = None,
                 record_event: bool = True) -> Edge:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM edges WHERE id=%s FOR UPDATE", (edge.id,)).fetchone()
            before = _dump(Edge(**row)) if row else None
            conn.execute(
                "INSERT INTO edges (id,type,src,dst,props,confidence,source,last_verified_at,locked,tombstoned,"
                "connection_info) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " ON CONFLICT (id) DO UPDATE SET props=EXCLUDED.props, confidence=EXCLUDED.confidence,"
                " source=EXCLUDED.source, last_verified_at=EXCLUDED.last_verified_at,"
                " locked=EXCLUDED.locked, tombstoned=EXCLUDED.tombstoned, connection_info=EXCLUDED.connection_info",
                (edge.id, edge.type, edge.src, edge.dst, Jsonb(edge.props), edge.confidence,
                 edge.source, edge.last_verified_at, edge.locked, edge.tombstoned, edge.connection_info),
            )
            after = _dump(edge)
            if record_event:
                self._event(conn, actor=actor, action=action or _infer_action(before, after),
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

    # ------------------------------------------------------------ registry

    def node_type_names(self) -> set[str]:
        with self.connect() as conn:
            return {r["name"] for r in conn.execute("SELECT name FROM node_types")}

    def type_registry(self) -> TypeRegistry:
        with self.connect() as conn:
            node_types = [r["name"] for r in conn.execute("SELECT name FROM node_types ORDER BY name")]
            pairs: dict[str, list[tuple[str, str]]] = {}
            for r in conn.execute("SELECT * FROM edge_type_pairs ORDER BY edge_type, src_type, dst_type"):
                pairs.setdefault(r["edge_type"], []).append((r["src_type"], r["dst_type"]))
            edge_types = [EdgeTypeInfo(name=r["name"], category=r["category"], description=r["description"],
                                       pairs=pairs.get(r["name"], []))
                          for r in conn.execute("SELECT * FROM edge_types ORDER BY name")]
        return TypeRegistry(node_types=node_types, edge_types=edge_types)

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

    def edge_type_exists(self, edge_type: str) -> bool:
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM edge_types WHERE name=%s", (edge_type,)).fetchone() is not None

    def edge_pair_allowed(self, edge_type: str, src_type: str, dst_type: str) -> bool:
        with self.connect() as conn:
            return conn.execute(
                "SELECT 1 FROM edge_type_pairs WHERE edge_type=%s AND src_type=%s AND dst_type=%s",
                (edge_type, src_type, dst_type),
            ).fetchone() is not None

    # ------------------------------------------------------------ traversal

    def neighbors(self, node_id: str, *, edge_types: Sequence[str] | None = None,
                  direction: str = "both", min_conf: float = 0.0) -> list[tuple[Edge, Node]]:
        if direction not in ("out", "in", "both"):
            raise ValueError(f"direction must be out|in|both, got {direction!r}")
        type_filter, tparams = "", []
        if edge_types:
            type_filter = " AND e.type = ANY(%s)"
            tparams = [[str(t) for t in edge_types]]
        queries = []
        if direction in ("out", "both"):
            queries.append(("e.src = %s", "e.dst"))
        if direction in ("in", "both"):
            queries.append(("e.dst = %s", "e.src"))
        out: list[tuple[Edge, Node]] = []
        with self.connect() as conn:
            for cond, other in queries:
                rows = conn.execute(
                    f"SELECT to_jsonb(e) AS e, to_jsonb(n) AS n FROM edges e JOIN nodes n ON n.id = {other}"
                    f" WHERE {cond} AND NOT e.tombstoned AND NOT n.tombstoned"
                    f" AND e.confidence >= %s AND n.confidence >= %s{type_filter} ORDER BY e.id",
                    (node_id, min_conf, min_conf, *tparams),
                ).fetchall()
                out.extend((Edge(**r["e"]), Node(**r["n"])) for r in rows)
        return out

    def subgraph(self, root: str, *, depth: int = 1, min_conf: float = 0.0) -> Subgraph:
        root_node = self.get_node(root)
        if root_node is None:
            return Subgraph()
        nodes = {root: root_node}
        frontier = {root}
        for _ in range(max(depth, 0)):
            nxt: set[str] = set()
            for nid in frontier:
                for _edge, other in self.neighbors(nid, min_conf=min_conf):
                    if other.id not in nodes:
                        nodes[other.id] = other
                        nxt.add(other.id)
            frontier = nxt
            if not frontier:
                break
        ids = list(nodes)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM edges WHERE src = ANY(%s) AND dst = ANY(%s) AND NOT tombstoned"
                " AND confidence >= %s ORDER BY id", (ids, ids, min_conf),
            ).fetchall()
        return Subgraph(nodes=list(nodes.values()), edges=[Edge(**r) for r in rows])

    # ------------------------------------------------------------ code facts

    def get_code_fact(self, repo_id: str, kind: str, key: str, *, include_tombstoned: bool = True) -> CodeFact | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM code_facts WHERE repo_id=%s AND kind=%s AND key=%s"
                + ("" if include_tombstoned else " AND NOT tombstoned"), (repo_id, kind, key),
            ).fetchone()
        return CodeFact(**row) if row else None

    def put_code_facts(self, facts: Sequence[CodeFact], *, actor: str, action: str | None = None,
                       record_events: bool = True) -> int:
        n = 0
        with self.connect() as conn:
            for f in facts:
                row = conn.execute(
                    "SELECT * FROM code_facts WHERE repo_id=%s AND kind=%s AND key=%s FOR UPDATE",
                    (f.repo_id, f.kind, f.key),
                ).fetchone()
                before = _dump(CodeFact(**row)) if row else None
                conn.execute(
                    "INSERT INTO code_facts (repo_id,kind,key,path,props,confidence,source,last_verified_at,"
                    "locked,tombstoned) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                    " ON CONFLICT (repo_id,kind,key) DO UPDATE SET path=EXCLUDED.path, props=EXCLUDED.props,"
                    " confidence=EXCLUDED.confidence, source=EXCLUDED.source,"
                    " last_verified_at=EXCLUDED.last_verified_at, locked=EXCLUDED.locked,"
                    " tombstoned=EXCLUDED.tombstoned",
                    (f.repo_id, f.kind, f.key, f.path, Jsonb(f.props), f.confidence, f.source,
                     f.last_verified_at, f.locked, f.tombstoned),
                )
                after = _dump(f)
                if record_events:
                    self._event(conn, actor=actor, action=action or _infer_action(before, after),
                                kind="code_fact", target_id=code_fact_id(f.repo_id, f.kind, f.key),
                                before=before, after=after)
                n += 1
        return n

    def list_code_facts(self, repo_id: str, *, kind: str | None = None) -> list[CodeFact]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM code_facts WHERE repo_id=%s AND NOT tombstoned"
                + (" AND kind=%s" if kind else "") + " ORDER BY kind, key",
                (repo_id, kind) if kind else (repo_id,),
            ).fetchall()
        return [CodeFact(**r) for r in rows]

    # ------------------------------------------------------------ events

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
