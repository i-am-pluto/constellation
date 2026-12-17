"""Per-source opt-in for private sources (T40).

Private sources are denied until a user grant is recorded. The grant store backend is overridable
(`GrantStore` protocol): in-memory by default, or graph-backed (`GraphGrantStore`), which records the
grant as a user fact (props flag on a Party node, source `user:<id>`, confidence 1.0, locked).
When a read is denied the gate raises `PrivacyDenied` and, if configured, emits an opt-in question
through a callback so the question flow can ask the user.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from constellation.graph.models import Node, NodeType, user_source
from constellation.questions.models import Question

PRIVATE_SOURCES: frozenset[str] = frozenset({"slack", "chat", "session_history"})
# connector category -> private source key, when the connector subtype itself is not a private key
PRIVATE_CATEGORY_SOURCES: dict[str, str] = {"communication": "chat"}
GRANT_PROP = "private_source_grants"


class PrivacyDenied(PermissionError):
    def __init__(self, source: str) -> None:
        super().__init__(f"private source {source!r} requires a user grant; ask the user to opt in first")
        self.source = source


class GrantStore(Protocol):
    def is_granted(self, source: str) -> bool: ...
    def grant(self, source: str, *, by: str) -> None: ...
    def revoke(self, source: str, *, by: str) -> None: ...


class InMemoryGrantStore:
    def __init__(self) -> None:
        self._granted: set[str] = set()

    def is_granted(self, source: str) -> bool:
        return source in self._granted

    def grant(self, source: str, *, by: str) -> None:
        self._granted.add(source)

    def revoke(self, source: str, *, by: str) -> None:
        self._granted.discard(source)


class GraphGrantStore:
    """Grants stored as a props flag on a Party node (default `party:user`), written as a user fact.
    `graph` needs get_node(id) and upsert_node(node, actor=...) (GraphService)."""

    def __init__(self, graph: Any, subject_id: str = "party:user") -> None:
        self.graph, self.subject_id = graph, subject_id

    def _granted(self) -> list[str]:
        node = self.graph.get_node(self.subject_id)
        return list(node.props.get(GRANT_PROP, [])) if node else []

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


def private_source_for(category: str = "", subtype: str = "") -> str | None:
    """Private source key a connector/scanner/script touches, or None when it is not private."""
    for key in (subtype, category):
        if key in PRIVATE_SOURCES:
            return key
    return PRIVATE_CATEGORY_SOURCES.get(category)


class PrivacyGate:
    def __init__(self, store: GrantStore | None = None,
                 ask: Callable[[Question], None] | None = None) -> None:
        self.store = store or InMemoryGrantStore()
        self.ask = ask
        self.pending: dict[str, Question] = {}

    def is_private(self, source: str | None) -> bool:
        return source is not None and source in PRIVATE_SOURCES

    def check(self, source: str | None) -> None:
        """Raise PrivacyDenied unless `source` is non-private or the user granted it."""
        if not self.is_private(source) or self.store.is_granted(source):  # type: ignore[arg-type]
            return
        assert source is not None
        if source not in self.pending:
            q = Question(id=f"grant:{source}", group="privacy", subject_id=source,
                         text=f"May I read {source.replace('_', ' ')} to help with this application?",
                         proposed={"grant": source}, confidence=0.0)
            self.pending[source] = q
            if self.ask:
                self.ask(q)
        raise PrivacyDenied(source)

    def check_connector(self, category: str = "", subtype: str = "") -> None:
        self.check(private_source_for(category, subtype))
