"""Incremental scan cache: per (repo, path) content hashes.

Flow: cache.changed_files(repo_ctx) -> ChangeSet (stages the new snapshot under change_set.scan_id);
run scanners on change_set.touched; cache.commit(scan_id) persists. A scan that is never committed
leaves the stored state untouched, so the next run re-reports the same changes.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from constellation.graph.scanners.models import ChangeSet, RepoContext
from constellation.graph.scanners.ports import ScanStateStore
from constellation.graph.scanners.walker import DEFAULT_MAX_FILE_BYTES, walk_repo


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
