"""Read documentation sources."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class KnowledgeDocs(Category):
    category: ClassVar[str] = "knowledge_docs"

    @abstractmethod
    def list_docs(self, scope: Scope, prefix: str = "") -> list[dict[str, Any]]:
        """List documents."""
        raise NotImplementedError

    @abstractmethod
    def read(self, scope: Scope, doc_ref: str) -> str:
        """Read one document."""
        raise NotImplementedError

    @abstractmethod
    def last_updated(self, scope: Scope, doc_ref: str) -> datetime | None:
        """Last modification time of a document (git commit time or file mtime)."""
        raise NotImplementedError

    @abstractmethod
    def draft_update(self, scope: Scope, doc_ref: str, graph_facts: dict[str, Any]) -> str:
        """Return the proposed new text for a document. MUST NOT write anything."""
        raise NotImplementedError

    @abstractmethod
    def search(self, scope: Scope, query: str) -> list[dict[str, Any]]:
        """Free-form search."""
        raise NotImplementedError

    @abstractmethod
    def raw(self, request: dict[str, Any]) -> Any:
        """Full-capability escape hatch."""
        raise NotImplementedError
