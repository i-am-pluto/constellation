"""Scanner contracts: what a scan is given and what it returns.

Deterministic layer-1 scanners are real code (reproducible output)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field

from constellation.graph.model.models import CodeFact, Edge, Node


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


@dataclass(frozen=True)
class FileEntry:
    path: str  # posix, relative to root
    size: int
    kind: str  # classification, see classify()


@dataclass
class ImportStats:
    nodes: int = 0
    edges: int = 0
    code_facts: int = 0
    stale_facts: int = 0
    renamed_ids: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ChangeSet:
    scan_id: str
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    first_scan: bool = False

    @property
    def touched(self) -> list[str]:
        """Files to (re)parse: added + changed (deleted files no longer exist)."""
        return sorted(self.added + self.changed)

    @property
    def empty(self) -> bool:
        return not (self.added or self.changed or self.deleted)
