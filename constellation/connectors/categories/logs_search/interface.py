"""Search application logs."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class LogsSearch(Category):
    category: ClassVar[str] = "logs_search"

    @abstractmethod
    def search(self, scope: Scope, query: str, since: datetime | None = None, until: datetime | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Default-path helper; scope has index pattern etc."""
        raise NotImplementedError

    @abstractmethod
    def raw_query(self, body: dict[str, Any], index: str | None = None) -> Any:
        """Run any native query against the backend, unrestricted.

        `index` is optional (a backend-specific target such as an index pattern); omit it for
        backends that have no such notion or to query the backend-wide endpoint.
        """
        raise NotImplementedError
