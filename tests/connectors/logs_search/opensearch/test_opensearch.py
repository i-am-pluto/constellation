from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from constellation.connectors.categories.logs_search.interface import LogsSearch
from constellation.connectors.mcp_remote import Unavailable
from constellation.connectors.plugins.logs_search.opensearch.plugin import READ_TOOLS, OpenSearchLogs
from constellation.connectors.registry import discover

# Structure-only fixtures with invented values (no real log data was recorded).
SEARCH_FIXTURE = {"hits": {"total": {"value": 3}, "hits": [
    {"_index": "app-logs-2026.12.17", "_id": f"id{i}",
     "_source": {"@timestamp": f"2026-12-17T10:0{i}:00Z", "level": "ERROR", "message": f"fake message {i}"}}
    for i in range(3)]}}
INDICES_FIXTURE = [{"index": "app-logs-2026.12.17", "docs.count": "42", "store.size": "1mb"}]
MAPPING_FIXTURE = {"app-logs-2026.12.17": {"mappings": {"properties": {"level": {"type": "keyword"}}}}}


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def call(self, tool, args=None):
        self.calls.append((tool, args))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        text = r if isinstance(r, str) else json.dumps(r)
        return [{"type": "text", "text": text}]


def plugin(*replies):
    c = FakeClient(*replies)
    return OpenSearchLogs("FAKE_OS", client=c), c


def test_is_logs_search_plugin():
    assert issubclass(OpenSearchLogs, LogsSearch)
    assert (OpenSearchLogs.category, OpenSearchLogs.subtype) == ("logs_search", "opensearch")
    assert OpenSearchLogs.skill_path().is_file()
    assert "index" in OpenSearchLogs.config_schema["scope"]


def test_default_client_is_read_only_allowlist():
    p = OpenSearchLogs("FAKE_OS")
    assert p._client.allowed_tools == READ_TOOLS == frozenset(
        {"ListIndexTool", "SearchIndexTool", "CountTool", "IndexMappingTool", "ListIndexPatternsTool"})
    assert p._client.server_key_prefix == "plugin:opensearch:opensearch|"
    with pytest.raises(PermissionError):
        p.raw("GenericOpenSearchApiTool", {"method": "DELETE", "path": "/x"})


def test_verify_ok_and_unavailable():
    p, c = plugin(INDICES_FIXTURE)
    assert p.verify()["ok"] is True and c.calls[0][0] == "ListIndexTool"
    p, _ = plugin(Unavailable("stored login for plugin:opensearch:opensearch| has expired; re-authenticate in Claude Code"))
    r = p.verify()
    assert r["ok"] is False and "re-authenticate" in r["detail"]


def test_search_builds_query_from_scope():
    p, c = plugin(SEARCH_FIXTURE)
    scope = {"index": "app-logs-*", "filters": [{"term": {"kubernetes.namespace_name": "fake-ns"}}]}
    since = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
    until = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    hits = p.search(scope, "level:ERROR", since=since, until=until, limit=5)
    assert [h["_id"] for h in hits] == ["id0", "id1", "id2"]
    assert hits[0]["message"] == "fake message 0" and hits[0]["_index"] == "app-logs-2026.12.17"
    tool, args = c.calls[0]
    assert tool == "SearchIndexTool" and args["index"] == "app-logs-*"
    body = args["query"]
    assert body["size"] == 5
    assert body["query"]["bool"]["must"] == [{"query_string": {"query": "level:ERROR"}}]
    f = body["query"]["bool"]["filter"]
    assert {"term": {"kubernetes.namespace_name": "fake-ns"}} in f
    assert {"range": {"@timestamp": {"gte": "2026-12-17T09:00:00Z", "lte": "2026-12-17T10:00:00Z"}}} in f


def test_search_empty_wildcard_and_no_index():
    p, c = plugin({"hits": {"total": {"value": 0}, "hits": []}})
    assert p.search({"index": "x-*"}, "*") == []
    assert c.calls[0][1]["query"]["query"]["bool"]["must"] == [{"match_all": {}}]
    with pytest.raises(ValueError):
        p.search({}, "a")


def test_text_with_preface_is_decoded():
    p, _ = plugin("Search results from app-logs-*:\n" + json.dumps(SEARCH_FIXTURE))
    assert len(p.search({"index": "app-logs-*"}, "*")) == 3


def test_raw_query_full_body_and_no_index():
    p, c = plugin(SEARCH_FIXTURE, SEARCH_FIXTURE)
    body = {"size": 0, "aggs": {"t": {"date_histogram": {"field": "@timestamp", "fixed_interval": "5m"}}}}
    assert p.raw_query(body, index="other-*") == SEARCH_FIXTURE
    assert c.calls[0] == ("SearchIndexTool", {"query": body, "index": "other-*"})
    p.raw_query({"query": {"match_all": {}}})
    assert "index" not in c.calls[1][1]


def test_discovery_helpers():
    p, c = plugin(INDICES_FIXTURE, MAPPING_FIXTURE, {"count": 7}, [{"name": "fake-*"}])
    assert p.list_indices("app-*") == INDICES_FIXTURE
    assert "level" in json.dumps(p.get_mapping("app-logs-*"))
    assert p.count("app-logs-*") == {"count": 7}
    assert p.list_index_patterns() == [{"name": "fake-*"}]
    assert [t for t, _ in c.calls] == ["ListIndexTool", "IndexMappingTool", "CountTool", "ListIndexPatternsTool"]
    assert c.calls[0][1] == {"index": "app-*"}


def test_missing_login_is_clear(tmp_path):
    p = OpenSearchLogs("FAKE_OS")
    p._client._path = tmp_path / "nope.json"
    with pytest.raises(Unavailable, match="no stored login"):
        p.search({"index": "x-*"}, "a")


def test_discovery_finds_plugin_without_core_edit():
    reg = discover()
    assert not [e for e in reg.errors if "logs_search/opensearch" in e], reg.errors
    info = reg.plugin("logs_search", "opensearch")
    assert info.cls is OpenSearchLogs
    assert info.skill_path and "list_indices.sh" in info.as_data()["scripts"]
    assert "opensearch" in reg.category("logs_search").plugins
    assert reg.category("logs_search").skill_path.read_text().strip()
