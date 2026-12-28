"""Where the content hashes of the last committed scan are kept."""

from __future__ import annotations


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
