"""Alert sources and on-call routing. Separate from communication; may route into a Communication connector via routes_to."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class Alerting(Category):
    category: ClassVar[str] = "alerting"

    @abstractmethod
    def poll(self, scope: Scope, since: datetime | None = None) -> list[dict[str, Any]]:
        """Pull alerts since a time (pull model; works without webhooks)."""
        raise NotImplementedError

    @abstractmethod
    def oncall(self, scope: Scope) -> list[dict[str, Any]]:
        """Who is on call for the scope."""
        raise NotImplementedError

    @abstractmethod
    def routing(self, scope: Scope) -> dict[str, Any]:
        """How alerts for the scope are routed."""
        raise NotImplementedError

    supports_receive: ClassVar[bool] = False

    def receive(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Optional push ingestion. Plugins that set supports_receive=True override this."""
        raise NotImplementedError("this alerting connector does not support receive")
