"""Postgres persistence for the graph (GraphRepository). SQL only, no merge policy.

Every write also appends a graph_events row in the same transaction.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.graph.models import (
    CodeFact,
    Edge,
    EdgeType,
    GraphEvent,
    Node,
    NodeType,
    Subgraph,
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
                (node.id, node.type.value, node.name, Jsonb(node.props), node.confidence, node.source,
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

    def list_nodes(self, *, type: NodeType | None = None, min_conf: float = 0.0,
                   include_tombstoned: bool = False, limit: int = 1000, offset: int = 0) -> list[Node]:
        where, params = ["confidence >= %s"], [min_conf]
        if type is not None:
            where.append("type = %s")
            params.append(type.value)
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
                "INSERT INTO edges (id,type,src,dst,props,confidence,source,last_verified_at,locked,tombstoned)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " ON CONFLICT (id) DO UPDATE SET props=EXCLUDED.props, confidence=EXCLUDED.confidence,"
                " source=EXCLUDED.source, last_verified_at=EXCLUDED.last_verified_at,"
                " locked=EXCLUDED.locked, tombstoned=EXCLUDED.tombstoned",
                (edge.id, edge.type.value, edge.src, edge.dst, Jsonb(edge.props), edge.confidence,
                 edge.source, edge.last_verified_at, edge.locked, edge.tombstoned),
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

    def list_edges(self, *, type: EdgeType | None = None, src: str | None = None, dst: str | None = None,
                   min_conf: float = 0.0, include_tombstoned: bool = False, limit: int = 1000,
                   offset: int = 0) -> list[Edge]:
        where, params = ["confidence >= %s"], [min_conf]
        for col, val in (("type", type.value if type else None), ("src", src), ("dst", dst)):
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

    def neighbors(self, node_id: str, *, edge_types: Sequence[EdgeType] | None = None,
                  direction: str = "both", min_conf: float = 0.0) -> list[tuple[Edge, Node]]:
        if direction not in ("out", "in", "both"):
            raise ValueError(f"direction must be out|in|both, got {direction!r}")
        type_filter, tparams = "", []
        if edge_types:
            type_filter = " AND e.type = ANY(%s)"
            tparams = [[t.value for t in edge_types]]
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

    def events(self, *, target_id: str | None = None, since: datetime | None = None,
               limit: int = 1000) -> list[GraphEvent]:
        where, params = [], []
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
