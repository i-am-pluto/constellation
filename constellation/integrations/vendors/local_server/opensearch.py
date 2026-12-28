"""OpenSearch or Elasticsearch over REST, read-only. OPENSEARCH_URL is the base URL; OPENSEARCH_AUTHORIZATION,
if set, is sent as the Authorization header (for example "Basic ..." or "ApiKey ...")."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from constellation.shared.redaction import scrub

INDEX_NAME = re.compile(r"^[A-Za-z0-9_.*,:\-]+$")  # index names and patterns only: no paths, no spaces
TIMEOUT_S = 30


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _index(index: str) -> str:
    if not index or not INDEX_NAME.match(index):
        raise ValueError(f"not an index name or pattern: {index!r}")
    return index


def request(method: str, path: str, body: Any = None) -> Any:
    base = os.environ.get("OPENSEARCH_URL", "").rstrip("/")
    if not base:
        raise RuntimeError("OPENSEARCH_URL is not set in the vendor settings")
    headers = {"Content-Type": "application/json"}
    if os.environ.get("OPENSEARCH_AUTHORIZATION"):
        headers["Authorization"] = os.environ["OPENSEARCH_AUTHORIZATION"]
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - URL from vendor settings
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"OpenSearch returned HTTP {exc.code}: {scrub(exc.read().decode()[:300])}") from None


def search_body(query: str, since: datetime | None = None, until: datetime | None = None, limit: int = 100,
                time_field: str = "@timestamp", filters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    must: list[dict[str, Any]] = []
    if query and query.strip() not in ("", "*"):
        must.append({"query_string": {"query": query}})
    clauses = list(filters or [])
    if since or until:
        window = {**({"gte": _iso(since)} if since else {}), **({"lte": _iso(until)} if until else {})}
        clauses.append({"range": {time_field: window}})
    return {"size": limit, "sort": [{time_field: {"order": "desc", "unmapped_type": "date"}}],
            "query": {"bool": {"must": must or [{"match_all": {}}], "filter": clauses}}}


def search(index: str, query: str = "*", since: datetime | None = None, until: datetime | None = None,
           limit: int = 100, time_field: str = "@timestamp", filters: list[dict[str, Any]] | None = None) -> list:
    reply = query_index(index, search_body(query, since, until, limit, time_field, filters))
    return [{"_index": h.get("_index"), "_id": h.get("_id"), **(h.get("_source") or {})}
            for h in (reply.get("hits") or {}).get("hits", [])]


def query_index(index: str, body: dict[str, Any]) -> Any:
    """Any _search body (aggregations, search_after, _source filtering)."""
    return request("POST", f"/{_index(index)}/_search", body)


query = query_index  # the tool name


def indices(pattern: str = "*") -> Any:
    return request("GET", f"/_cat/indices/{_index(pattern)}?format=json")


def mapping(index: str) -> Any:
    return request("GET", f"/{_index(index)}/_mapping")


def count(index: str, body: dict[str, Any] | None = None) -> Any:
    return request("POST", f"/{_index(index)}/_count", body or {"query": {"match_all": {}}})
