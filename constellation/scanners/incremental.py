"""Incremental scan cache: per (repo, path) content hashes.

Flow: cache.changed_files(repo_ctx) -> ChangeSet (stages the new snapshot under change_set.scan_id);
run scanners on change_set.touched; cache.commit(scan_id) persists. A scan that is never committed
leaves the stored state untouched, so the next run re-reports the same changes.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from constellation.scanners.base import RepoContext
from constellation.scanners.walker import DEFAULT_MAX_FILE_BYTES, walk_repo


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


class ScanStateStore(Protocol):
    def load(self, repo_id: str) -> dict[str, str]: ...
    def replace(self, repo_id: str, scan_id: str, hashes: dict[str, str]) -> None: ...


class MemoryScanStateStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, str]] = {}

    def load(self, repo_id: str) -> dict[str, str]:
        return dict(self._data.get(repo_id, {}))

    def replace(self, repo_id: str, scan_id: str, hashes: dict[str, str]) -> None:
        self._data[repo_id] = dict(hashes)


class PostgresScanStateStore:
    """Backed by the scan_state table (migration 002). Takes an open psycopg 3 connection."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def load(self, repo_id: str) -> dict[str, str]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT path, content_hash FROM scan_state WHERE repo_id = %s", (repo_id,))
            return {p: h for p, h in cur.fetchall()}

    def replace(self, repo_id: str, scan_id: str, hashes: dict[str, str]) -> None:
        with self._conn.transaction(), self._conn.cursor() as cur:
            cur.execute("DELETE FROM scan_state WHERE repo_id = %s", (repo_id,))
            cur.executemany(
                "INSERT INTO scan_state (repo_id, path, content_hash, scan_id) VALUES (%s, %s, %s, %s)",
                [(repo_id, p, h, scan_id) for p, h in hashes.items()],
            )


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


class IncrementalCache:
    def __init__(self, store: ScanStateStore, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> None:
        self._store = store
        self._max = max_file_bytes
        self._pending: dict[str, tuple[str, dict[str, str]]] = {}

    def changed_files(self, repo_ctx: RepoContext) -> ChangeSet:
        current = {
            e.path: hash_file(Path(repo_ctx.root) / e.path)
            for e in walk_repo(repo_ctx.root, self._max)
        }
        previous = self._store.load(repo_ctx.repo_id)
        scan_id = uuid.uuid4().hex
        self._pending[scan_id] = (repo_ctx.repo_id, current)
        return ChangeSet(
            scan_id=scan_id,
            added=sorted(p for p in current if p not in previous),
            changed=sorted(p for p in current if p in previous and previous[p] != current[p]),
            deleted=sorted(p for p in previous if p not in current),
            first_scan=not previous,
        )

    def commit(self, scan_id: str) -> None:
        repo_id, hashes = self._pending.pop(scan_id)  # KeyError for unknown/already committed id
        self._store.replace(repo_id, scan_id, hashes)

    def discard(self, scan_id: str) -> None:
        self._pending.pop(scan_id, None)
