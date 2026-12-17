"""Read cost data for applications."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class CostObservability(Category):
    category: ClassVar[str] = "cost_observability"

    @abstractmethod
    def cost(self, scope: Scope, since: datetime | None = None, until: datetime | None = None, group_by: str | None = None) -> dict[str, Any]:
        """Default-path helper; scope has dashboard filter."""
        raise NotImplementedError

    def metrics(self, scope: Scope, **params: Any) -> dict[str, Any]:
        """Optional default-path helper: what the cost source can report (charts, columns, metrics) for this scope."""
        raise NotImplementedError

    @abstractmethod
    def raw_query(self, body: dict[str, Any]) -> Any:
        """Run any native query, unrestricted."""
        raise NotImplementedError
