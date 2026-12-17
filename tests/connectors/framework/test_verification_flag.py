from __future__ import annotations

import json

from constellation.connectors.registry import discover

GUESSED = {("cost_observability", "superset"), ("alerting", "radar"), ("task_tracking", "jira")}
LOCAL = {("knowledge_docs", "markdown"), ("communication", "webhook")}


def test_flag_present_for_every_discovered_plugin():
    reg = discover(use_entry_points=False)
    plugins = reg.plugins()
    assert plugins
    for p in plugins:
        d = p.as_data()
        assert isinstance(d["verified"], bool)
        assert "checked_on" in d and "verification_notes" in d
    by = {(p.category, p.subtype): p.as_data() for p in plugins}
    for key in GUESSED:  # may be verified once a real recording exists, then evidence must point at it
        d = by[key]
        assert d["verification_notes"]
        if d["verified"]:
            assert d["checked_on"]
    for key in LOCAL:
        assert by[key]["verified"] is True


def test_malformed_file_is_unverified(plugins_dir):
    (plugins_dir / "logs_search" / "dummy" / "verification.json").write_text("{not json")
    d = discover(plugins_dir, use_entry_points=False).plugin("logs_search", "dummy").as_data()
    assert d["verified"] is False
    assert "malformed" in d["verification_notes"]


def test_missing_file_is_unverified(plugins_dir):
    d = discover(plugins_dir, use_entry_points=False).plugin("logs_search", "dummy").as_data()
    assert d["verified"] is False
    assert d["verification_notes"] == "no verification record"


def test_new_plugin_dir_with_file_needs_no_core_edit(plugins_dir):
    (plugins_dir / "logs_search" / "dummy" / "verification.json").write_text(json.dumps(
        {"verified": True, "checked_on": "2026-01-02", "evidence": "x", "notes": "ok"}))
    d = discover(plugins_dir, use_entry_points=False).plugin("logs_search", "dummy").as_data()
    assert (d["verified"], d["checked_on"], d["verification_notes"]) == (True, "2026-01-02", "ok")
