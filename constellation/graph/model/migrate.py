"""Minimal migration runner: applies every NNN_*.sql in graph/migrations/, once, in numeric order.

Call `run_migrations(database_url)` at app startup. Idempotent and safe across concurrent starters
(serialised with a Postgres advisory lock).
"""

from __future__ import annotations

import re
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_FILE_RE = re.compile(r"^(\d+)_.+\.sql$")
_LOCK_KEY = 7_310_001  # arbitrary app-level advisory lock id


def discover(migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[int, str, Path]]:
    found = []
    for p in migrations_dir.iterdir():
        m = _FILE_RE.match(p.name)
        if m:
            found.append((int(m.group(1)), p.name, p))
    found.sort()
    versions = [v for v, _, _ in found]
    if len(versions) != len(set(versions)):
        raise RuntimeError(f"duplicate migration numbers in {migrations_dir}")
    return found


def run_migrations(database_url: str, migrations_dir: Path | None = None) -> list[str]:
    """Apply pending migrations; return the file names applied by this call."""
    files = discover(migrations_dir or MIGRATIONS_DIR)
    applied_now: list[str] = []
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_LOCK_KEY,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " version INTEGER PRIMARY KEY, name TEXT NOT NULL,"
                " applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for version, name, path in files:
                if version in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute(
                        "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)", (version, name)
                    )
                applied_now.append(name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_KEY,))
    return applied_now
