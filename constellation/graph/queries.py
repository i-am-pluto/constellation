"""Read helpers on top of the store/service: walk, low-confidence listing, missing-edge listing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from constellation.graph.models import Edge, EdgeType, Node, NodeType
from constellation.graph.store import PostgresGraphStore


@dataclass
class ConnectorLink:
    node: Node
    edge: Edge  # edge.props carries the application scope


@dataclass
class ApplicationWalk:
    application: Node
    repositories: list[Node] = field(default_factory=list)
    log_connectors: list[ConnectorLink] = field(default_factory=list)
    owners: list[Node] = field(default_factory=list)
    # owner party id -> communication connectors the owner is notified via
    owner_channels: dict[str, list[ConnectorLink]] = field(default_factory=dict)


def walk(graph: Any, application_id: str, *, min_conf: float = 0.0) -> ApplicationWalk | None:
    """Application -> repository (inbound `contains`), log connectors (`logs_in`), owners (`owned_by`)
    and each owner's channels (`notifies_via`). `graph` is a GraphService or store (needs `neighbors`)."""
    app = graph.get_node(application_id)
    if app is None or app.type != NodeType.APPLICATION:
        return None
    out = ApplicationWalk(application=app)
    out.repositories = [n for _e, n in graph.neighbors(
        application_id, edge_types=[EdgeType.CONTAINS], direction="in", min_conf=min_conf)]
    out.log_connectors = [ConnectorLink(n, e) for e, n in graph.neighbors(
        application_id, edge_types=[EdgeType.LOGS_IN], direction="out", min_conf=min_conf)]
    out.owners = [n for _e, n in graph.neighbors(
        application_id, edge_types=[EdgeType.OWNED_BY], direction="out", min_conf=min_conf)]
    for owner in out.owners:
        out.owner_channels[owner.id] = [ConnectorLink(n, e) for e, n in graph.neighbors(
            owner.id, edge_types=[EdgeType.NOTIFIES_VIA], direction="out", min_conf=min_conf)]
    return out


def low_confidence(store: PostgresGraphStore, *, below: float = 0.7, limit: int = 500
                   ) -> tuple[list[Node], list[Edge]]:
    """Live (not tombstoned) nodes and edges with confidence < `below`, lowest first."""
    with store.connect() as conn:
        n = conn.execute("SELECT * FROM nodes WHERE NOT tombstoned AND confidence < %s"
                         " ORDER BY confidence, id LIMIT %s", (below, limit)).fetchall()
        e = conn.execute("SELECT * FROM edges WHERE NOT tombstoned AND confidence < %s"
                         " ORDER BY confidence, id LIMIT %s", (below, limit)).fetchall()
    return [Node(**r) for r in n], [Edge(**r) for r in e]


def nodes_missing_edge(store: PostgresGraphStore, node_type: NodeType, edge_type: EdgeType,
                       *, direction: str = "out", limit: int = 1000) -> list[Node]:
    """Live nodes of `node_type` with no live `edge_type` edge in `direction` (out|in).
    e.g. applications with no owned_by -> nodes_missing_edge(store, APPLICATION, OWNED_BY)."""
    if direction not in ("out", "in"):
        raise ValueError("direction must be 'out' or 'in'")
    col = "src" if direction == "out" else "dst"
    with store.connect() as conn:
        rows = conn.execute(
            f"SELECT n.* FROM nodes n WHERE n.type = %s AND NOT n.tombstoned AND NOT EXISTS ("
            f" SELECT 1 FROM edges e WHERE e.{col} = n.id AND e.type = %s AND NOT e.tombstoned)"
            f" ORDER BY n.id LIMIT %s", (node_type.value, edge_type.value, limit)).fetchall()
    return [Node(**r) for r in rows]
