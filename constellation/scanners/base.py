"""Scanner contracts (T00). Deterministic layer-1 scanners are real code (reproducible output).

Code-graph tools are optional helpers exposed as scanners behind this same interface; the agent
decides whether to use them and records the path in each fact's `source` (scanner:<name>+tool:<x>).
Tools are extractors, never sources of truth.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field

from constellation.graph.models import CodeFact, Edge, Node

__all__ = ["CodeFact", "RepoContext", "ScanResult", "Scanner"]

# Deterministic facts use confidence in this range.
DETERMINISTIC_CONFIDENCE = (0.90, 0.95)


class RepoContext(BaseModel):
    root: Path  # local checkout
    repo_id: str  # Repository node id, "repository:<key>"
    name: str
    remote_url: str | None = None
    head_sha: str | None = None


class ScanResult(BaseModel):
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    code_facts: list[CodeFact] = Field(default_factory=list)


class Scanner(ABC):
    name: ClassVar[str]

    @abstractmethod
    def supports(self, repo_ctx: RepoContext) -> bool: ...

    @abstractmethod
    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        """changed_files=None means full scan; otherwise re-parse only those (hash cache).
        Results must have metadata pre-filled (source `scanner:<name>`)."""
