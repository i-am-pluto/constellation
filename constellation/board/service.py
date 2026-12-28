"""Task board on the graph. Tasks are `task` nodes; creation and moves are the only writes.

Creation is idempotent on `dedupe_key` (node id derives from it), and a rejected key stays
suppressed (the rejected task is returned, nothing new is created). Moves are guarded by the
transition table and compare-and-set on the current status under a row lock.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from constellation.board.exceptions import InvalidTransition, StatusConflict, TaskNotFound
from constellation.board.models import BOARD_COLUMNS, TaskProps, TaskStatus
from constellation.board.transitions import TRANSITIONS
from constellation.shared.redaction import scrub
from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.graph.model.service import GraphService
from constellation.graph.model.exceptions import GraphValidationError

EVIDENCE_MAX = 4000
TITLE_MAX = 200
REASON_MAX = 500
LINK_TYPES = {NodeType.APPLICATION, NodeType.REPOSITORY}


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

        app_id, repo_id = self._resolve_links(linked or [])
        self._require_tracker(tracker_id)
        props = TaskProps(
            title=_cap(title, TITLE_MAX), source=_cap(source, TITLE_MAX), dedupe_key=dedupe_key,
            evidence=_cap(evidence, EVIDENCE_MAX), application_id=app_id, repository_id=repo_id,
            tracker_id=tracker_id, external_ref=external_ref,
        )
        node = Node(id=tid, type=NodeType.TASK, name=props.title,
                    props=props.model_dump(mode="json"), confidence=1.0, source=actor, locked=True)
        created = self.graph.store.insert_node(node, actor=actor)
        if not created:  # lost a race with a concurrent creator
            return self.graph.store.get_node(tid, include_tombstoned=True), False  # type: ignore[return-value]
        self._link_task(tid, (app_id, repo_id), tracker_id, actor)
        return node, True

    def _resolve_links(self, linked: list[str]) -> tuple[str | None, str | None]:
        """The first application and the first repository among `linked`, which must all be one or the other."""
        app_id = repo_id = None
        for nid in linked:
            n = self.graph.get_node(nid)
            if n is None or n.type not in LINK_TYPES:
                raise GraphValidationError(f"linked node {nid!r} must be an existing application or repository")
            if n.type == NodeType.APPLICATION:
                app_id = app_id or nid
            else:
                repo_id = repo_id or nid
        return app_id, repo_id

    def _require_tracker(self, tracker_id: str | None) -> None:
        if tracker_id is not None:
            c = self.graph.get_node(tracker_id)
            if c is None or c.type != NodeType.CONNECTOR:
                raise GraphValidationError(f"tracker {tracker_id!r} must be an existing connector")

    def _link_task(self, tid: str, concerned: tuple[str | None, str | None], tracker_id: str | None,
                   actor: str) -> None:
        for target in concerned:
            if target:
                self.graph.upsert_edge(Edge(type=EdgeType.CONCERNS, src=tid, dst=target,
                                            confidence=1.0, source=actor), actor=actor)
        if tracker_id:
            self.graph.upsert_edge(Edge(type=EdgeType.TRACKED_IN, src=tid, dst=tracker_id,
                                        confidence=1.0, source=actor), actor=actor)

    # ------------------------------------------------------------ move

    def move(self, tid: str, *, to: TaskStatus, expected: TaskStatus, reason: str | None = None,
             actor: str) -> Node:
        if to == TaskStatus.REJECTED and not (reason and reason.strip()):
            raise ValueError("rejecting a task requires a reason")

        def moved(before: Node) -> Node:
            if before.type != NodeType.TASK:
                raise TaskNotFound(tid)
            current = TaskStatus(before.props["status"])
            if current != expected:
                raise StatusConflict(expected.value, current.value)
            if to not in TRANSITIONS[current]:
                raise InvalidTransition(f"cannot move {current.value} -> {to.value}")
            props = {**before.props, "status": to.value}
            if to == TaskStatus.REJECTED:
                props["rejection_reason"] = _cap(reason or "", REASON_MAX)
            return before.model_copy(update={"props": props, "last_verified_at": datetime.now(timezone.utc)})

        after = self.graph.store.change_node(tid, moved, actor=actor)
        if after is None:
            raise TaskNotFound(tid)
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
