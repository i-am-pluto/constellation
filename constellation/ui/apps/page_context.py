"""What the application templates show: an application's facts, links and gaps."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from constellation.graph.links import service as links
from constellation.graph.model.models import LOW_CONFIDENCE, Edge, EdgeType, Node
from constellation.graph.model.service import GraphService

CONNECTOR_EDGES = (EdgeType.LOGS_IN, EdgeType.ALERTS_TO, EdgeType.TRACKED_IN, EdgeType.COSTS_IN,
                   EdgeType.OBSERVED_IN, EdgeType.DOCUMENTED_IN, EdgeType.NOTIFIES_VIA)


def _ts(m: Node | Edge) -> str:
    return m.last_verified_at.strftime("%Y-%m-%d %H:%M")


def live_only(items: list[Any]) -> list[Any]:
    return [i for i in items if not i.tombstoned]


def _item(edge: Edge, other: Node) -> dict[str, Any]:
    conf = min(edge.confidence, other.confidence)
    return {"name": other.name, "id": other.id, "relation": edge.type, "scope": edge.props,
            "confidence": conf, "low": conf < LOW_CONFIDENCE, "last_verified": _ts(edge)}


def _live_node_lookup(svc: GraphService) -> Callable[[str], Node | None]:
    """Get a node by id, at most once each; a tombstoned node counts as absent."""
    cache: dict[str, Node | None] = {}

    def node(i: str) -> Node | None:
        if i not in cache:
            n = svc.get_node(i)
            cache[i] = n if n is not None and not n.tombstoned else None
        return cache[i]

    return node


def _related(node: Callable[[str], Node | None], edges: list[Edge], types: tuple[EdgeType, ...],
             end: str) -> list[dict[str, Any]]:
    """The rows for the edges of these types, naming the node at their `end` (src or dst)."""
    rows = []
    for e in edges:
        other = node(getattr(e, end))
        if e.type in types and other is not None:
            rows.append(_item(e, other))
    return rows


def _gaps(repositories: list, owners: list, deployments: list, connectors: list) -> list[str]:
    have = {c["relation"] for c in connectors}
    return [g for g, ok in (("repository", repositories), ("owner", owners), ("deployment", deployments),
                            ("logs connector", EdgeType.LOGS_IN.value in have),
                            ("alerting connector", EdgeType.ALERTS_TO.value in have)) if not ok]


def _app_header(app: Node) -> dict[str, Any]:
    return {"id": app.id, "name": app.name, "confidence": app.confidence,
            "low": app.confidence < LOW_CONFIDENCE, "last_verified": _ts(app)}


def app_view(svc: GraphService, app: Node) -> dict[str, Any]:
    out = live_only(svc.list_edges(src=app.id, limit=5000))
    inc = live_only(svc.list_edges(dst=app.id, limit=5000))
    node = _live_node_lookup(svc)
    repositories = _related(node, [e for e in inc if e.type == EdgeType.CONTAINS], (EdgeType.CONTAINS,), "src")
    owners = _related(node, out, (EdgeType.OWNED_BY,), "dst")
    deployments = _related(node, out, (EdgeType.DEPLOYED_AS,), "dst")
    connectors = _related(node, out, CONNECTOR_EDGES, "dst")
    gaps = _gaps(repositories, owners, deployments, connectors)
    rows = repositories + owners + deployments + connectors
    confs = [app.confidence] + [r["confidence"] for r in rows]
    stamps = [app.last_verified_at] + [e.last_verified_at for e in out + inc]
    return {"app": _app_header(app),
            "repositories": repositories, "owners": owners, "deployments": deployments,
            "connectors": connectors, "links": links.peers(svc, app.id), "gaps": gaps,
            "avg_confidence": sum(confs) / len(confs), "low_count": sum(c < LOW_CONFIDENCE for c in confs),
            "newest_verified": max(stamps).strftime("%Y-%m-%d %H:%M")}
