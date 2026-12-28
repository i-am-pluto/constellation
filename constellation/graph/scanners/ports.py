"""The interfaces of a scanner and of the incremental scan state.

Code-graph tools are optional helpers exposed as scanners behind this same interface; the agent
decides whether to use them and records the path in each fact's `source` (scanner:<name>+tool:<x>).
Tools are extractors, never sources of truth."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import ClassVar, Protocol

from constellation.graph.scanners.models import RepoContext, ScanResult


class Scanner(ABC):
    name: ClassVar[str]

    @abstractmethod
    def supports(self, repo_ctx: RepoContext) -> bool: ...

    @abstractmethod
    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        """changed_files=None means full scan; otherwise re-parse only those (hash cache).
        Results must have metadata pre-filled (source `scanner:<name>`)."""


class ScanStateStore(Protocol):
    def load(self, repo_id: str) -> dict[str, str]: ...
    def replace(self, repo_id: str, scan_id: str, hashes: dict[str, str]) -> None: ...
