"""The nodes and edges collected from one catalog file (higher confidence wins)."""

from __future__ import annotations

from typing import Any

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.graph.scanners.models import ScanResult


class CatalogGraph:
    def __init__(self, source: str, catalog_file: str, referenced_confidence: float) -> None:
        self.source = source
        self.catalog_file = catalog_file
        self._referenced_confidence = referenced_confidence
        self._nodes: dict[str, Node] = {}
        self._edges: dict[str, Edge] = {}

    def put_node(self, n: Node) -> None:
        old = self._nodes.get(n.id)
        if old is None or n.confidence > old.confidence:
            self._nodes[n.id] = n

    def put_edge(self, type_: EdgeType, src: str, dst: str, conf: float,
                 props: dict[str, Any] | None = None) -> None:
        e = Edge(type=type_, src=src, dst=dst, confidence=conf, source=self.source,
                 props={"catalog_file": self.catalog_file, **(props or {})})
        old = self._edges.get(e.id)
        if old is None or e.confidence > old.confidence:
            self._edges[e.id] = e

    def put_referenced(self, type_: NodeType, nid: str, key: str, props: dict[str, Any]) -> str:
        """A stub for an entity only named by a reference."""
        self.put_node(Node(id=nid, type=type_, name=key.split("/")[-1], confidence=self._referenced_confidence,
                           source=self.source,
                           props={**props, "referenced_only": True, "catalog_file": self.catalog_file}))
        return nid

    def result(self) -> ScanResult:
        return ScanResult(nodes=list(self._nodes.values()), edges=list(self._edges.values()))
