"""The built-in vendor library: local bundles that ship with Constellation, and the catalog of official plugins."""

from __future__ import annotations

import sys

from constellation.vendors.bundle import read_plugin
from constellation.vendors.library import CATALOG, LOCAL_BUNDLES, catalog_entry


def test_every_local_bundle_reads_and_runs_this_python():
    assert {"kubernetes", "gitlab", "opensearch", "webhook", "markdown-docs"} <= set(LOCAL_BUNDLES)
    for name, path in LOCAL_BUNDLES.items():
        manifest = read_plugin(path)
        # context-repo has none: the directory category skill covers it, and several directories share the bundle
        assert manifest.skills or name == "context-repo", name
        server = next(iter(manifest.servers.values()))
        assert server["command"] == sys.executable and server["args"][:2] == ["-m", "constellation.vendors.local_server"]


def test_catalog_pins_official_plugins():
    by_id = {e["id"]: e for e in CATALOG}
    assert by_id["notion"]["source"] == "https://github.com/makenotion/claude-code-notion-plugin.git"
    assert by_id["atlassian"]["categories"] == ["docs", "tracking"]
    assert all(len(e["ref"]) == 40 for e in CATALOG if e["kind"] == "plugin" and e["source"].startswith("https"))
    assert catalog_entry("markdown-docs")["source"] == str(LOCAL_BUNDLES["markdown-docs"])


def test_category_skills_exist():
    from constellation.vendors.library import category_skill

    for category in ("docs", "comms", "tracking", "logs", "alerts", "source", "runtime", "cost"):
        text = category_skill(category).read_text()
        assert text.startswith("---\nname: ") and "connection info" in text.lower()
