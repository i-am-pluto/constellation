"""Read repositories and changes from a source host."""

from __future__ import annotations

from abc import abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from constellation.connectors.base import Category, Scope


class SourceControl(Category):
    category: ClassVar[str] = "source_control"

    @abstractmethod
    def get_repo(self, scope: Scope) -> dict[str, Any]:
        """Repository metadata."""
        raise NotImplementedError

    @abstractmethod
    def list_changes(self, scope: Scope, since: datetime | None = None) -> list[dict[str, Any]]:
        """Commits/merge requests since a time."""
        raise NotImplementedError

    @abstractmethod
    def read_file(self, scope: Scope, path: str, ref: str | None = None) -> str:
        """Read a file at a ref."""
        raise NotImplementedError

    @abstractmethod
    def search(self, scope: Scope, query: str) -> list[dict[str, Any]]:
        """Free-form code/repo search."""
        raise NotImplementedError

    @abstractmethod
    def merge_requests(self, scope: Scope, state: str = "opened", since: datetime | None = None) -> list[dict[str, Any]]:
        """Merge/pull requests, optionally filtered by state and last-updated time."""
        raise NotImplementedError

    @abstractmethod
    def pipelines(self, scope: Scope, ref: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        """CI pipelines, optionally filtered by ref and status."""
        raise NotImplementedError

    @abstractmethod
    def deployments(self, scope: Scope, environment: str | None = None) -> list[dict[str, Any]]:
        """Deployments, optionally filtered by environment name."""
        raise NotImplementedError

    def repo_info(self, scope: Scope) -> dict[str, Any]:
        """Alias of get_repo."""
        return self.get_repo(scope)

    @abstractmethod
    def raw(self, request: dict[str, Any] | list[str]) -> Any:
        """Full-capability escape hatch: a request dict or the raw argument list of the host CLI/API."""
        raise NotImplementedError
