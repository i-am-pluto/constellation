"""The edges of one docs scan, de-duplicated by id (higher confidence wins)."""

from __future__ import annotations

from constellation.graph.model.models import Edge, EdgeType


class DocumentEdges:
    def __init__(self, source: str) -> None:
        self.source = source
        self.by_id: dict[str, Edge] = {}

    def add(self, type_: EdgeType, src: str, dst: str, conf: float, props: dict | None = None) -> None:
        e = Edge(type=type_, src=src, dst=dst, confidence=conf, source=self.source, props=props or {})
        cur = self.by_id.get(e.id)
        if cur is None or conf > cur.confidence:
            self.by_id[e.id] = e
