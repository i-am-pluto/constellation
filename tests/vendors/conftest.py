"""Builders for vendor bundles on disk, and the test database."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations

DB_URL = os.environ.get("GRAPH_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test")
ECHO_SERVER = Path(__file__).resolve().parents[1] / "fixtures" / "echo_mcp_server.py"


def echo_stdio() -> dict:
    """An MCP server config for the echo test server: `echo` is read-only, `shout` is not."""
    return {"type": "stdio", "command": sys.executable, "args": [str(ECHO_SERVER)]}


def make_plugin(root: Path, *, name: str = "notes", mcp: dict | None = None, mcp_wrapped: bool = True,
                skills: dict[str, str] | None = None, manifest: dict | None = None) -> Path:
    """A Claude plugin directory: .claude-plugin/plugin.json, skills/<name>/SKILL.md, optional .mcp.json."""
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        manifest if manifest is not None else {"name": name, "version": "1.0.0", "description": f"{name} plugin"}))
    for skill, description in (skills if skills is not None else {"notes-docs": "How to read the notes wiki"}).items():
        (root / "skills" / skill).mkdir(parents=True, exist_ok=True)
        (root / "skills" / skill / "SKILL.md").write_text(
            f"---\nname: {skill}\ndescription: {description}\n---\n\n# {skill}\n\nSteps.\n")
    if mcp is not None:
        (root / ".mcp.json").write_text(json.dumps({"mcpServers": mcp} if mcp_wrapped else mcp))
    return root


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def clean_vendors(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE vendors CASCADE")
    return db_url
