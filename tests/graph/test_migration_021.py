"""021: a database holding a local vendor from vendors/library/ and the old category names moves to the new layout."""

from __future__ import annotations

import shutil
from pathlib import Path

import psycopg
import pytest

import constellation
from constellation.graph.model.migrate import MIGRATIONS_DIR, discover, run_migrations
from constellation.integrations.vendors import service
from constellation.integrations.vendors.store import VendorStore
from tests.vendors.conftest import DB_URL

SCHEMA = "migration_021"
PACKAGE = Path(constellation.__file__).parent
NOTION = "https://github.com/makenotion/claude-code-notion-plugin.git"


@pytest.fixture
def schema_url():
    """An empty schema of its own, so the database starts before 021."""
    try:
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            c.execute(f"CREATE SCHEMA {SCHEMA}")
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    yield f"{DB_URL}?options=-csearch_path%3D{SCHEMA}%2Cpublic"  # public: where the pg_trgm operators live
    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute(f"DROP SCHEMA {SCHEMA} CASCADE")


def test_an_old_local_vendor_and_old_category_names_are_upgraded(schema_url, tmp_path, monkeypatch):
    before = tmp_path / "before"
    before.mkdir()
    for version, _, path in discover():
        if version < 21:
            shutil.copy(path, before)
    run_migrations(schema_url, before)
    old_source = str(PACKAGE / "vendors" / "library" / "markdown-docs")
    with psycopg.connect(schema_url, autocommit=True) as c:
        for vid, source in (("wiki", old_source), ("notion", NOTION), ("mine", "/srv/library/markdown-docs")):
            c.execute("INSERT INTO vendors (id, name, kind, source, categories, skills) VALUES (%s, %s, 'plugin', %s,"
                      " '{docs}', '[{\"name\": \"markdown-docs\", \"description\": \"\", \"path\": \"/x\"}]')",
                      (vid, vid, source))
        c.execute("INSERT INTO nodes (id, type, name, props, confidence, source, last_verified_at) VALUES"
                  " ('connector:a', 'connector', 'a', '{\"category\": \"logs_search\", \"subtype\": \"x\"}', 1,"
                  " 'user:t', now()),"
                  " ('connector:b', 'connector', 'b', '{\"category_hint\": \"communication\"}', 1, 'user:t', now())")

        c.execute("UPDATE vendors SET servers = '{\"wiki\": {\"args\": [\"-m\", \"constellation.vendors.local_server\","
                  " \"markdown\"]}}' WHERE id = 'wiki'")

    assert run_migrations(schema_url) == [name for version, name, _ in discover() if version >= 21]
    with psycopg.connect(schema_url, autocommit=True) as c:  # safe to run again
        c.execute((MIGRATIONS_DIR / "021_connector_layout.sql").read_text())
        props = dict(c.execute("SELECT id, props FROM nodes").fetchall())
    assert props == {"connector:a": {"category": "logs", "subtype": "x"}, "connector:b": {"category_hint": "comms"}}

    store = VendorStore(schema_url)
    wiki, notion, mine = store.get("wiki"), store.get("notion"), store.get("mine")
    assert wiki.source == str(PACKAGE / "integrations" / "connectors" / "docs" / "markdown-docs")
    assert wiki.servers["wiki"]["args"] == ["-m", "constellation.integrations.vendors.local_server", "markdown"]
    assert wiki.subtype == "markdown-docs" and wiki.skills == []
    assert notion.subtype == "notion" and notion.source == NOTION and notion.skills
    assert mine.subtype is None and mine.source == "/srv/library/markdown-docs" and mine.skills
    monkeypatch.setenv("CONSTELLATION_DATA_DIR", str(tmp_path / "data"))
    assert "markdown-docs" in service.refetch(wiki).servers  # an update works from the new folder
