"""GraphService: the merge rules that decide whether a write may change a fact, on top of PostgresGraphStore.

Rules (every write that is not a user's is a scanner or model write):
- user write: confidence forced to 1.0, locked, props REPLACED, always applied; only a user write can
  restore a tombstoned fact.
- non-user write is ignored if the target is tombstoned, locked, or the writer ranks lower.
- identical re-seen fact: only last_verified_at is refreshed (no graph_events row).
- equal rank: new write wins, props shallow-merged. Higher rank (scanner over model): wins, props replaced.
- deletes only tombstone.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, TypeVar

from constellation.graph.models import (
    CodeFact,
    Edge,
    GraphEvent,
    Node,
    Subgraph,
    TypeRegistry,
    source_rank,
    user_source,
)
from constellation.graph.store import PostgresGraphStore, code_fact_id

RANK_USER = 3
T = TypeVar("T", Node, Edge, CodeFact)


class GraphValidationError(ValueError):
    """A node or edge type is unknown, an edge endpoint is missing, or the edge type does not join those node types."""


def _content(obj: Node | Edge | CodeFact) -> tuple:
    extra = {Node: lambda o: (o.name,), CodeFact: lambda o: (o.path,)}.get(type(obj), lambda o: ())(obj)
    return (*extra, obj.props, obj.confidence, obj.source)


def _decide(existing: T | None, incoming: T) -> tuple[T | None, str | None, bool]:
    """Return (object to write | None, event action override | None, record_event)."""
    inc_rank = source_rank(incoming.source)
    if inc_rank == RANK_USER:
        update: dict[str, Any] = {"confidence": 1.0, "locked": True}
        if isinstance(existing, Edge) and not incoming.connection_info:
            update["connection_info"] = existing.connection_info
        return incoming.model_copy(update=update), None, True
    if existing is None:
        return incoming.model_copy(update={"locked": False, "tombstoned": False}), None, True
    if existing.tombstoned or existing.locked:
        return None, None, False
    ex_rank = source_rank(existing.source)
    if inc_rank < ex_rank:
        return None, None, False
    if _content(existing) == _content(incoming):
        return existing.model_copy(update={"last_verified_at": incoming.last_verified_at}), None, False
    props = {**existing.props, **incoming.props} if inc_rank == ex_rank else incoming.props
    update = {"props": props, "locked": False, "tombstoned": False}
    if isinstance(existing, Edge) and not incoming.connection_info:
        update["connection_info"] = existing.connection_info  # a rescan never erases a person's note
    return incoming.model_copy(update=update), None, True


class GraphService:
    """Reads and writes the graph, applying the merge rules in the module docstring to every write."""

    def __init__(self, store: PostgresGraphStore) -> None:
        self.store = store
        self._known_node_types: set[str] = set()  # cache of node_types; reloaded when a name is missing

    # ------------------------------------------------------------ types

    def type_registry(self) -> TypeRegistry:
        return self.store.type_registry()

    def _check_node_type(self, type_name: str) -> None:
        if type_name not in self._known_node_types:
            self._known_node_types = self.store.node_type_names()
        if type_name not in self._known_node_types:
            raise GraphValidationError(f"unknown node type {type_name!r}: add it to node_types first")

    # ------------------------------------------------------------ nodes

    def upsert_node(self, node: Node, *, actor: str) -> Node:
        self._check_node_type(node.type)
        existing = self.store.get_node(node.id, include_tombstoned=True)
        new, action, rec = _decide(existing, node)
        if new is None:
            return existing  # type: ignore[return-value]
        return self.store.put_node(new, actor=actor, action=action, record_event=rec)

    def get_node(self, node_id: str) -> Node | None:
        return self.store.get_node(node_id)

    def search(self, query: str, *, type: str | None = None, limit: int = 25) -> list[Node]:
        """Nodes whose name or id contains `query`, best matches first (see PostgresGraphStore.search_nodes)."""
        return self.store.search_nodes(query, type=type, limit=max(1, min(limit, 100)))

    def list_nodes(self, *, type: str | None = None, min_conf: float = 0.0,
                   limit: int = 1000, offset: int = 0) -> list[Node]:
        return self.store.list_nodes(type=type, min_conf=min_conf, limit=limit, offset=offset)

    def delete_node(self, node_id: str, *, actor: str) -> None:
        existing = self.store.get_node(node_id, include_tombstoned=True)
        if existing is None:
            raise KeyError(node_id)
        self._tombstone(existing, actor, self.store.put_node)

    # ------------------------------------------------------------ edges

    def _validate_edge(self, edge: Edge) -> None:
        if not self.store.edge_type_exists(edge.type):
            raise GraphValidationError(f"unknown edge type {edge.type!r}")
        src = self.store.get_node(edge.src, include_tombstoned=True)
        dst = self.store.get_node(edge.dst, include_tombstoned=True)
        if src is None or dst is None:
            raise GraphValidationError(f"edge {edge.id}: missing endpoint node(s)")
        if not self.store.edge_pair_allowed(edge.type, src.type, dst.type):
            raise GraphValidationError(f"edge type {edge.type!r} does not allow {src.type} -> {dst.type}")

    def upsert_user_fact(self, kind: str, spec: dict[str, Any], *, by: str) -> Node | Edge:
        """Write a node or edge a person confirmed: confidence 1, locked, source user:<by>."""
        source = user_source(by)
        full = {**spec, "confidence": 1.0, "source": source, "locked": True}
        if kind == "edge":
            return self.upsert_edge(Edge(**full), actor=source)
        if not full.get("name") and isinstance(full.get("id"), str):  # a model may propose a node without a name
            full["name"] = full["id"].partition(":")[2] or full["id"]
        return self.upsert_node(Node(**full), actor=source)

    def upsert_edge(self, edge: Edge, *, actor: str) -> Edge:
        self._validate_edge(edge)
        existing = self.store.get_edge(edge.id, include_tombstoned=True)
        new, action, rec = _decide(existing, edge)
        if new is None:
            return existing  # type: ignore[return-value]
        return self.store.put_edge(new, actor=actor, action=action, record_event=rec)

    def get_edge(self, edge_id: str) -> Edge | None:
        return self.store.get_edge(edge_id)

    def set_connection_info(self, edge_id: str, text: str, *, actor: str) -> Edge:
        """Replace the connection info note on an edge. A person's note, so it is recorded under their name."""
        existing = self.store.get_edge(edge_id)
        if existing is None:
            raise KeyError(edge_id)
        return self.store.put_edge(existing.model_copy(update={"connection_info": text}), actor=actor,
                                   action="update")

    def list_edges(self, *, type: str | None = None, src: str | None = None, dst: str | None = None,
                   min_conf: float = 0.0, limit: int = 1000, offset: int = 0) -> list[Edge]:
        return self.store.list_edges(type=type, src=src, dst=dst, min_conf=min_conf, limit=limit, offset=offset)

    def delete_edge(self, edge_id: str, *, actor: str) -> None:
        existing = self.store.get_edge(edge_id, include_tombstoned=True)
        if existing is None:
            raise KeyError(edge_id)
        self._tombstone(existing, actor, self.store.put_edge)

    def _tombstone(self, existing: Node | Edge, actor: str, put: Any, *, action: str | None = None) -> Node | Edge:
        """Tombstone only. A user also locks it (confidence 1.0, source user); others cannot touch locked."""
        if existing.tombstoned:
            return existing
        if source_rank(actor) == RANK_USER:
            upd = {"tombstoned": True, "locked": True, "confidence": 1.0, "source": actor}
        elif existing.locked or source_rank(actor) < source_rank(existing.source):
            return existing
        else:
            upd = {"tombstoned": True}
        return put(existing.model_copy(update=upd), actor=actor, action=action)

    # ------------------------------------------------------------ traversal passthrough

    def neighbors(self, node_id: str, *, edge_types: Sequence[str] | None = None,
                  direction: str = "both", min_conf: float = 0.0) -> list[tuple[Edge, Node]]:
        return self.store.neighbors(node_id, edge_types=edge_types, direction=direction, min_conf=min_conf)

    def subgraph(self, root: str, *, depth: int = 1, min_conf: float = 0.0) -> Subgraph:
        return self.store.subgraph(root, depth=depth, min_conf=min_conf)

    # ------------------------------------------------------------ code facts

    def upsert_code_facts(self, facts: Sequence[CodeFact], *, actor: str) -> int:
        to_write, to_refresh = [], []
        for f in facts:
            if self.store.get_node(f.repo_id, include_tombstoned=True) is None:
                raise GraphValidationError(f"code fact repo {f.repo_id!r} does not exist")
            existing = self.store.get_code_fact(f.repo_id, f.kind, f.key)
            new, _action, rec = _decide(existing, f)
            if new is None:
                continue
            (to_write if rec else to_refresh).append(new)
        self.store.put_code_facts(to_refresh, actor=actor, record_events=False)
        return self.store.put_code_facts(to_write, actor=actor) + len(to_refresh)

    def events(self, *, target_id: str | None = None, since: datetime | None = None,
               limit: int = 1000) -> list[GraphEvent]:
        return self.store.events(target_id=target_id, since=since, limit=limit)

    # ------------------------------------------------------------ user answers

    def apply_user_answer(self, target_id: str, action: str, value: dict[str, Any] | None,
                          *, user_id: str) -> Node | Edge | None:
        """accept: confirm (conf 1.0, user, locked, restores if tombstoned). edit: same, props replaced
        by `value`. reject: tombstone (user, locked, confidence 1.0). Unknown target -> None."""
        if action not in ("accept", "reject", "edit"):
            raise ValueError(f"unknown action {action!r}")
        if action == "edit" and value is None:
            raise ValueError("edit requires a value (the new props)")
        actor = f"user:{user_id}"
        existing: Node | Edge | None = self.store.get_node(target_id, include_tombstoned=True)
        put = self.store.put_node
        if existing is None:
            existing = self.store.get_edge(target_id, include_tombstoned=True)
            put = self.store.put_edge
        if existing is None:
            return None
        if action == "reject":
            if existing.tombstoned:
                return existing
            return put(existing.model_copy(update={
                "tombstoned": True, "locked": True, "confidence": 1.0, "source": actor,
                "last_verified_at": datetime.now(existing.last_verified_at.tzinfo)}),
                actor=actor, action="reject")
        upd: dict[str, Any] = {"confidence": 1.0, "source": actor, "locked": True, "tombstoned": False,
                               "last_verified_at": datetime.now(existing.last_verified_at.tzinfo)}
        if action == "edit":
            upd["props"] = dict(value or {})
        return put(existing.model_copy(update=upd), actor=actor)


# code_fact_id re-exported for callers that need event target ids
__all__ = ["GraphService", "GraphValidationError", "code_fact_id"]
