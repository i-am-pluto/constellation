"""The nodes and edges of one manifest scan, de-duplicated by id (higher confidence wins)."""

from __future__ import annotations

from constellation.graph.model.models import Edge, Node
from constellation.graph.scanners.models import ScanResult


class CollectedGraph:
    def __init__(self) -> None:
        self._nodes: dict[str, Node] = {}
        self._edges: dict[str, Edge] = {}

    def put_node(self, n: Node) -> None:
        old = self._nodes.get(n.id)
        if old is None or n.confidence > old.confidence:
            if old:
                n.props = {**old.props, **n.props}
            self._nodes[n.id] = n

    def put_edge(self, e: Edge) -> None:
        old = self._edges.get(e.id)
        if old is None or e.confidence > old.confidence:
            self._edges[e.id] = e

    def result(self) -> ScanResult:
        return ScanResult(
            nodes=[self._nodes[k] for k in sorted(self._nodes)],
            edges=[self._edges[k] for k in sorted(self._edges)],
        )
