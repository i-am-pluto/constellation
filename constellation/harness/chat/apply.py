"""Make sure an accepted proposal is in the graph as a locked user fact.

The answer route already applies a confirm_fact when the person answers. This runs after the answer arrives
and only writes what is still missing (e.g. a live waiter whose answer came from somewhere else, or an
existing fact that the route only confirmed while the proposal changes it). It reuses the route's `_upsert`.
"""

from __future__ import annotations

from typing import Any

from constellation.graph.models import Edge, EdgeType, Node, edge_id, user_source


def fact_id(kind: str, spec: dict[str, Any]) -> str:
    if kind == "edge":
        return edge_id(EdgeType(spec["type"]), spec["src"], spec["dst"])
    return spec["id"]


def build(kind: str, spec: dict[str, Any], by: str = "local") -> Node | Edge:
    """Validate a proposed spec the way it will be written (user fact)."""
    full = {**spec, "confidence": 1.0, "source": user_source(by), "locked": True}
    if kind == "edge":
        return Edge(**full)
    if not full.get("name") and isinstance(full.get("id"), str):
        full["name"] = full["id"].partition(":")[2] or full["id"]
    return Node(**full)


def _matches(existing: Node | Edge, want: Node | Edge) -> bool:
    if existing.tombstoned or not existing.locked or not existing.source.startswith("user:"):
        return False
    if isinstance(want, Node) and existing.name != want.name:
        return False
    return all(existing.props.get(k) == v for k, v in want.props.items())


def ensure_applied(graph: Any, kind: str, spec: dict[str, Any], *, action: str, value: Any, by: str) -> bool:
    """After accept/edit: write the fact unless it is already there. Returns True when this call wrote it."""
    from constellation.api.routers.sessions import _upsert

    if action == "edit" and isinstance(value, dict) and isinstance(value.get(kind), dict):
        spec = value[kind]
    want = build(kind, spec, by)
    tid = fact_id(kind, spec)
    store = graph.store
    existing = store.get_node(tid, include_tombstoned=True) if kind == "node" else store.get_edge(
        tid, include_tombstoned=True)
    if existing is not None and _matches(existing, want):
        return False
    src = user_source(by)
    _upsert(graph, kind, {**spec, "confidence": 1.0, "source": src, "locked": True}, src)
    return True
