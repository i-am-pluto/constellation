"""opensearch tools: the OpenSearch (or Elasticsearch) REST API at OPENSEARCH_URL, read-only."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from constellation.integrations.vendors.local_server import opensearch

# Structure-only fixtures with invented values.
SEARCH = {"hits": {"total": {"value": 3}, "hits": [
    {"_index": "app-logs-2026.12.17", "_id": f"id{i}",
     "_source": {"@timestamp": f"2026-12-17T10:0{i}:00Z", "level": "ERROR", "message": f"fake message {i}"}}
    for i in range(3)]}}


class FakeApi:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.replies.pop(0)


@pytest.fixture
def api(monkeypatch):
    def install(*replies):
        fake = FakeApi(*replies)
        monkeypatch.setattr(opensearch, "request", fake)
        return fake
    return install


def test_search_builds_query(api):
    fake = api(SEARCH)
    hits = opensearch.search("app-logs-*", "level:ERROR", since=datetime(2026, 12, 17, 9, tzinfo=timezone.utc),
                             until=datetime(2026, 12, 17, 10, tzinfo=timezone.utc), limit=5,
                             filters=[{"term": {"kubernetes.namespace_name": "fake-ns"}}])
    assert [h["_id"] for h in hits] == ["id0", "id1", "id2"]
    assert hits[0]["message"] == "fake message 0" and hits[0]["_index"] == "app-logs-2026.12.17"
    method, path, body = fake.calls[0]
    assert (method, path) == ("POST", "/app-logs-*/_search") and body["size"] == 5
    assert body["query"]["bool"]["must"] == [{"query_string": {"query": "level:ERROR"}}]
    assert {"term": {"kubernetes.namespace_name": "fake-ns"}} in body["query"]["bool"]["filter"]
    assert {"range": {"@timestamp": {"gte": "2026-12-17T09:00:00Z", "lte": "2026-12-17T10:00:00Z"}}} \
        in body["query"]["bool"]["filter"]


def test_search_wildcard_matches_all(api):
    fake = api({"hits": {"hits": []}})
    assert opensearch.search("x-*", "*") == []
    assert fake.calls[0][2]["query"]["bool"]["must"] == [{"match_all": {}}]


def test_query_passes_any_body(api):
    fake = api(SEARCH)
    body = {"size": 0, "aggs": {"t": {"date_histogram": {"field": "@timestamp", "fixed_interval": "5m"}}}}
    assert opensearch.query("other-*", body) == SEARCH
    assert fake.calls[0] == ("POST", "/other-*/_search", body)


def test_indices_mapping_count(api):
    fake = api([{"index": "a"}], {"a": {"mappings": {}}}, {"count": 4})
    assert opensearch.indices("app-*") == [{"index": "a"}]
    assert fake.calls[0][:2] == ("GET", "/_cat/indices/app-*?format=json")
    assert opensearch.mapping("a") == {"a": {"mappings": {}}}
    assert opensearch.count("a")["count"] == 4


@pytest.mark.parametrize("index", ["../_security", "a b", "a/_doc", ""])
def test_rejects_unsafe_index_names(api, index):
    fake = api()
    with pytest.raises(ValueError):
        opensearch.query(index, {})
    assert fake.calls == []


def test_request_needs_url(monkeypatch):
    monkeypatch.delenv("OPENSEARCH_URL", raising=False)
    with pytest.raises(RuntimeError, match="OPENSEARCH_URL"):
        opensearch.request("GET", "/_cat/indices")
