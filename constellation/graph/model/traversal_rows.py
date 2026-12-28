"""Following edges from a node: its neighbours and the subgraph around it."""

from __future__ import annotations

from collections.abc import Sequence

from constellation.graph.model.models import Edge, Node, Subgraph
from constellation.graph.model.node_rows import NodeRows


class TraversalRows(NodeRows):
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
        nodes = self._reachable_nodes(root_node, depth, min_conf)
        ids = list(nodes)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM edges WHERE src = ANY(%s) AND dst = ANY(%s) AND NOT tombstoned"
                " AND confidence >= %s ORDER BY id", (ids, ids, min_conf),
            ).fetchall()
        return Subgraph(nodes=list(nodes.values()), edges=[Edge(**r) for r in rows])

    def _reachable_nodes(self, root: Node, depth: int, min_conf: float) -> dict[str, Node]:
        """Breadth-first from `root`, up to `depth` hops."""
        nodes = {root.id: root}
        frontier = {root.id}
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
        return nodes
