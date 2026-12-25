"""Permission to read private vendors (people's conversations, for example Slack).

A run leaves a private vendor out until a person allows it (vendors/skill_stack.py). The permission is a user
fact: a list of vendor ids in a props flag on a Party node, written with source `user:<id>`, confidence 1,
locked. Answering the question `grant:<vendor id>` records it.
"""

from __future__ import annotations

from typing import Any

from constellation.graph.models import Node, NodeType, source_kind, user_source

GRANT_PROP = "private_source_grants"


class GraphGrantStore:
    """Grants stored as a props flag on a Party node (default `party:user`), written as a user fact.
    `graph` needs get_node(id) and upsert_node(node, actor=...) (GraphService)."""

    def __init__(self, graph: Any, subject_id: str = "party:user") -> None:
        self.graph, self.subject_id = graph, subject_id

    def _granted(self) -> list[str]:
        node = self.graph.get_node(self.subject_id)
        if node is None or source_kind(node.source) != "user":  # a model-written flag grants nothing
            return []
        return list(node.props.get(GRANT_PROP, []))

    def _write(self, sources: list[str], by: str) -> None:
        node = self.graph.get_node(self.subject_id)
        props = dict(node.props) if node else {"kind": "person"}
        props[GRANT_PROP] = sorted(set(sources))
        src = user_source(by)
        self.graph.upsert_node(Node(
            id=self.subject_id, type=NodeType.PARTY, name=node.name if node else self.subject_id.split(":", 1)[1],
            props=props, confidence=1.0, source=src, locked=True), actor=src)

    def is_granted(self, source: str) -> bool:
        return source in self._granted()

    def grant(self, source: str, *, by: str) -> None:
        self._write([*self._granted(), source], by)

    def revoke(self, source: str, *, by: str) -> None:
        self._write([s for s in self._granted() if s != source], by)
