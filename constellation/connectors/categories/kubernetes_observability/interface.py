"""Read-only view of cluster runtime state."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class KubernetesObservability(Category):
    category: ClassVar[str] = "kubernetes_observability"

    @abstractmethod
    def get(self, scope: Scope, kind: str, name: str | None = None) -> list[dict[str, Any]]:
        """Get resources of a kind in the scope namespace."""
        raise NotImplementedError

    @abstractmethod
    def logs(self, scope: Scope, pod: str, tail: int = 200) -> str:
        """Pod logs."""
        raise NotImplementedError

    @abstractmethod
    def events(self, scope: Scope, limit: int = 100) -> list[dict[str, Any]]:
        """Recent events."""
        raise NotImplementedError

    @abstractmethod
    def raw(self, args: list[str]) -> Any:
        """Run any read-only native command with these arguments, unrestricted."""
        raise NotImplementedError

    # Default-path helpers built on the abstract methods; plugins may override them.
    def pods(self, scope: Scope) -> list[dict[str, Any]]:
        """Pods in the scope namespace."""
        return self.get(scope, "pods")

    def describe(self, scope: Scope, kind: str, name: str) -> str:
        """Human-readable description of one resource (read-only)."""
        ns = scope.get("namespace")
        args = ["describe", kind, name] + (["-n", ns] if ns else [])
        return str(self.raw(args))
