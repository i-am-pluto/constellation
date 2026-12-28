"""The connector catalog: local bundles that ship with Constellation, pinned official plugins and the skills."""

from __future__ import annotations

import sys
from pathlib import Path

import psycopg
import pytest

from constellation.integrations.connectors import catalog
from constellation.integrations.connectors.catalog import CATALOG, catalog_entry, subtype_names
from constellation.graph.model.models import EdgeType, NodeType
from constellation.integrations.vendors.bundle import read_plugin

LOCAL = {e["id"]: Path(e["source"]) for e in CATALOG if not e["source"].startswith("https")}
CATEGORIES = {"docs", "comms", "logs", "alerts", "tracking", "cost", "source", "runtime", "database", "interface",
              "directory"}


def test_every_local_bundle_reads_and_runs_this_python():
    assert {"kubernetes", "gitlab", "opensearch", "webhook", "markdown-docs", "docker-logs",
            "context-repo"} <= set(LOCAL)
    for name, path in LOCAL.items():
        manifest = read_plugin(path)
        assert not manifest.skills, name  # the subtype SKILL.md is the only skill, read by assembly
        server = next(iter(manifest.servers.values()))
        assert server["command"] == sys.executable and server["args"][:2] == ["-m", "constellation.integrations.vendors.local_server"]


def test_catalog_pins_official_plugins():
    by_id = {e["id"]: e for e in CATALOG}
    assert by_id["notion"]["source"] == "https://github.com/makenotion/claude-code-notion-plugin.git"
    assert by_id["atlassian"]["categories"] == ["docs", "tracking"]
    assert all(len(e["ref"]) == 40 for e in CATALOG if e["source"].startswith("https"))
    assert catalog_entry("markdown-docs")["source"] == str(LOCAL["markdown-docs"])


def test_every_entry_has_a_skill_and_only_known_categories():
    for entry in CATALOG:
        assert catalog.subtype_skill(entry["id"]), entry["id"]
        assert set(entry["categories"]) <= CATEGORIES, entry["id"]
        assert Path(catalog.ROOT / entry["categories"][0] / entry["id"] / "subtype.json").is_file(), entry["id"]
        assert entry["id"] in subtype_names(entry["id"])


def test_aliases_name_the_same_subtype():
    assert subtype_names("atlassian") == {"atlassian", "jira", "confluence"}
    assert "elasticsearch" in subtype_names("opensearch")
    assert subtype_names("nope") == set()


@pytest.mark.parametrize("category", sorted(CATEGORIES))
def test_every_category_has_a_skill(category):
    text = catalog.category_skill(category)
    assert text.startswith("# ")
    if category not in ("directory", "interface"):  # neither is used through a vendor's connection info
        assert "connection info" in text.lower()


def test_category_vocabulary_is_the_folder_names(db_url):
    with psycopg.connect(db_url) as c:
        rows = c.execute("SELECT DISTINCT category FROM edge_types WHERE category IS NOT NULL AND name = ANY(%s)",
                         ([t.value for t in EdgeType],)).fetchall()
    folders = {p.name for p in catalog.ROOT.iterdir() if (p / "SKILL.md").is_file()}
    assert {r[0] for r in rows} == CATEGORIES == folders


def test_the_database_skill_looks_without_writing():
    text = catalog.category_skill("database")
    assert "stores_data_in" in text and "Read only" in text


def test_every_builtin_node_type_has_a_skill_and_custom_ones_none():
    assert all(catalog.node_skill(t.value) for t in NodeType)
    assert catalog.node_skill("dataset") is None
