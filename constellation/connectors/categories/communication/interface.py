"""Send and read messages in a chat/notification system."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class Communication(Category):
    category: ClassVar[str] = "communication"

    @abstractmethod
    def send(self, scope: Scope, message: str, thread: str | None = None) -> dict[str, Any]:
        """Post a message. scope carries channel/target from the edge."""
        raise NotImplementedError

    @abstractmethod
    def read(self, scope: Scope, since: datetime | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Read recent messages."""
        raise NotImplementedError

    @abstractmethod
    def raw(self, request: dict[str, Any]) -> Any:
        """Full-capability escape hatch: any call the tool supports."""
        raise NotImplementedError
