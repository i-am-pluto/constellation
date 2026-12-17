"""Search and manage work items in an issue tracker."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class ConfirmationRequired(Exception):
    """A write was attempted without an explicit confirm=True."""


class TaskTracking(Category):
    category: ClassVar[str] = "task_tracking"

    @abstractmethod
    def search(self, scope: Scope, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Free-form search."""
        raise NotImplementedError

    @abstractmethod
    def get(self, scope: Scope, key: str) -> dict[str, Any]:
        """Fetch one item."""
        raise NotImplementedError

    @abstractmethod
    def create(self, scope: Scope, title: str, body: str = "", *, confirm: bool = False, **fields: Any) -> dict[str, Any]:
        """Create an item. Writes need confirm=True; otherwise raise ConfirmationRequired."""
        raise NotImplementedError

    @abstractmethod
    def update(self, scope: Scope, key: str, *, confirm: bool = False, **fields: Any) -> dict[str, Any]:
        """Update an item. Writes need confirm=True."""
        raise NotImplementedError

    @abstractmethod
    def comment(self, scope: Scope, key: str, body: str, *, confirm: bool = False) -> dict[str, Any]:
        """Add a comment to an item. Writes need confirm=True."""
        raise NotImplementedError

    @abstractmethod
    def raw(self, request: dict[str, Any]) -> Any:
        """Full-capability escape hatch (any tool API call). Non-read requests need confirm."""
        raise NotImplementedError
