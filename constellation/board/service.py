"""Task board on the graph. Tasks are `task` nodes; creation and moves are the only writes.

Creation is idempotent on `dedupe_key` (node id derives from it), and a rejected key stays
suppressed (the rejected task is returned, nothing new is created). Moves are guarded by the
transition table and compare-and-set on the current status under a row lock.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from constellation.board.models import BOARD_COLUMNS, TRANSITIONS, TaskProps, TaskStatus
from constellation.connectors.scrub import scrub
from constellation.graph.models import Edge, EdgeType, Node, NodeType
from constellation.graph.service import GraphService, GraphValidationError

EVIDENCE_MAX = 4000
TITLE_MAX = 200
REASON_MAX = 500
LINK_TYPES = {NodeType.APPLICATION, NodeType.REPOSITORY}


class TaskNotFound(KeyError):
    pass


class InvalidTransition(ValueError):
    pass


class StatusConflict(Exception):
    """expected_status did not match the stored status (concurrent move)."""

    def __init__(self, expected: str, actual: str) -> None:
        super().__init__(f"expected status {expected!r} but task is {actual!r}")
        self.actual = actual


def task_id(dedupe_key: str) -> str:
    return "task:" + hashlib.sha256(dedupe_key.encode()).hexdigest()[:24]


def _cap(text: str, limit: int) -> str:
    text = scrub(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


class BoardService:
    def __init__(self, graph: GraphService) -> None:
        self.graph = graph

    # ------------------------------------------------------------ create

    def create(self, *, title: str, source: str, dedupe_key: str, linked: list[str] | None = None,
               evidence: str = "", tracker_id: str | None = None, external_ref: str | None = None,
               actor: str) -> tuple[Node, bool]:
        """Returns (task, created). Existing dedupe_key (incl. rejected) returns the existing task."""
        if not title.strip() or not dedupe_key.strip() or not source.strip():
            raise ValueError("title, source and dedupe_key are required")
        tid = task_id(dedupe_key)
        existing = self.graph.store.get_node(tid, include_tombstoned=True)
        if existing is not None:
            return existing, False

        app_id = repo_id = None
        for nid in linked or []:
            n = self.graph.get_node(nid)
            if n is None or n.type not in LINK_TYPES:
                raise GraphValidationError(f"linked node {nid!r} must be an existing application or repository")
            if n.type == NodeType.APPLICATION:
                app_id = app_id or nid
            else:
                repo_id = repo_id or nid
        if tracker_id is not None:
            c = self.graph.get_node(tracker_id)
            if c is None or c.type != NodeType.CONNECTOR:
                raise GraphValidationError(f"tracker {tracker_id!r} must be an existing connector")

        props = TaskProps(
            title=_cap(title, TITLE_MAX), source=_cap(source, TITLE_MAX), dedupe_key=dedupe_key,
            evidence=_cap(evidence, EVIDENCE_MAX), application_id=app_id, repository_id=repo_id,
            tracker_id=tracker_id, external_ref=external_ref,
        )
        node = Node(id=tid, type=NodeType.TASK, name=props.title,
                    props=props.model_dump(mode="json"), confidence=1.0, source=actor)
        node = node.model_copy(update={"locked": True})
        created = self._insert(node, actor)
        if not created:  # lost a race with a concurrent creator
            return self.graph.store.get_node(tid, include_tombstoned=True), False  # type: ignore[return-value]

        for target in (app_id, repo_id):
            if target:
                self.graph.upsert_edge(Edge(type=EdgeType.CONCERNS, src=tid, dst=target,
                                            confidence=1.0, source=actor), actor=actor)
        if tracker_id:
            self.graph.upsert_edge(Edge(type=EdgeType.TRACKED_IN, src=tid, dst=tracker_id,
                                        confidence=1.0, source=actor), actor=actor)
        return node, True

    def _insert(self, node: Node, actor: str) -> bool:
        store = self.graph.store
        with store.connect() as conn:
            row = conn.execute(
                "INSERT INTO nodes (id,type,name,props,confidence,source,last_verified_at,locked,tombstoned)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id",
                (node.id, node.type.value, node.name, _jsonb(node.props), node.confidence, node.source,
                 node.last_verified_at, node.locked, node.tombstoned),
            ).fetchone()
            if row is None:
                return False
            store._event(conn, actor=actor, action="create", kind="node", target_id=node.id,
                         before=None, after=_dump(node))
        return True

    # ------------------------------------------------------------ move

    def move(self, tid: str, *, to: TaskStatus, expected: TaskStatus, reason: str | None = None,
             actor: str) -> Node:
        if to == TaskStatus.REJECTED and not (reason and reason.strip()):
            raise ValueError("rejecting a task requires a reason")
        store = self.graph.store
        with store.connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id=%s AND type='task' AND NOT tombstoned FOR UPDATE",
                               (tid,)).fetchone()
            if row is None:
                raise TaskNotFound(tid)
            before = Node(**row)
            current = TaskStatus(before.props["status"])
            if current != expected:
                raise StatusConflict(expected.value, current.value)
            if to not in TRANSITIONS[current]:
                raise InvalidTransition(f"cannot move {current.value} -> {to.value}")
            props = {**before.props, "status": to.value}
            if to == TaskStatus.REJECTED:
                props["rejection_reason"] = _cap(reason or "", REASON_MAX)
            after = before.model_copy(update={"props": props, "last_verified_at": datetime.now(timezone.utc)})
            conn.execute("UPDATE nodes SET props=%s, last_verified_at=%s WHERE id=%s",
                         (_jsonb(props), after.last_verified_at, tid))
            store._event(conn, actor=actor, action="update", kind="node", target_id=tid,
                         before=_dump(before), after=_dump(after))
        return after

    # ------------------------------------------------------------ read

    def get(self, tid: str) -> Node:
        n = self.graph.get_node(tid)
        if n is None or n.type != NodeType.TASK:
            raise TaskNotFound(tid)
        return n

    def list(self, *, status: TaskStatus | None = None, app: str | None = None) -> list[Node]:
        nodes = self.graph.list_nodes(type=NodeType.TASK, limit=5000)
        return [n for n in nodes
                if (status is None or n.props.get("status") == status.value)
                and (app is None or app in (n.props.get("application_id"), n.props.get("repository_id")))]

    def board(self, *, app: str | None = None) -> dict[str, list[Node]]:
        cols: dict[str, list[Node]] = {s.value: [] for s in BOARD_COLUMNS}
        for n in self.list(app=app):
            cols.setdefault(n.props.get("status", "todo"), []).append(n)
        return cols


def _jsonb(v: Any) -> Any:
    from psycopg.types.json import Jsonb

    return Jsonb(v)


def _dump(model: Node) -> dict[str, Any]:
    import json

    return json.loads(model.model_dump_json())
