"""OpenSearch logs plugin on the remote MCP server, using the login Claude Code already holds.

Transport and credentials live in `constellation.connectors.mcp_remote.McpRemote` (token read at call
time, never stored). Only the read-only tools below are reachable; anything else raises PermissionError.
`endpoint_ref` is kept for the connector node but carries no secret; an optional env var of that name may
override the server URL.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, ClassVar, Protocol

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.logs_search.interface import LogsSearch
from constellation.connectors.mcp_remote import McpRemote, Unavailable

SERVER_KEY_PREFIX = "plugin:opensearch:opensearch|"
SERVER_URL = None  # no default server: the env var named by endpoint_ref gives the URL
READ_TOOLS = frozenset({"ListIndexTool", "SearchIndexTool", "CountTool", "IndexMappingTool",
                        "ListIndexPatternsTool"})


class _Client(Protocol):
    def call(self, tool: str, args: dict[str, Any] | None = None) -> list[Any]: ...


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode(content: list[Any]) -> Any:
    """MCP text content -> parsed JSON when the text holds JSON (possibly after a one-line preface), else text."""
    text = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                return json.loads(text[i:])
            except ValueError:
                break
    return text


class OpenSearchLogs(SubtypePlugin, LogsSearch):
    category: ClassVar[str] = "logs_search"
    subtype: ClassVar[str] = "opensearch"
    config_schema: ClassVar[dict[str, Any]] = {
        "endpoint_ref": "label for the connector; optional env var of that name overrides the server URL",
        "auth": "Claude Code's stored MCP login (mounted credential file); no secret in the graph",
        "scope": {
            "index": "index pattern, e.g. app-logs-*",
            "time_field": "default @timestamp",
            "filters": "optional list of extra bool filter clauses (native query DSL)",
            "sort_field": "optional, defaults to time_field",
        },
    }

    def __init__(self, endpoint_ref: str, client: _Client | None = None) -> None:
        super().__init__(endpoint_ref)
        self._client = client or McpRemote(SERVER_KEY_PREFIX, os.environ.get(endpoint_ref) or SERVER_URL,
                                           allowed_tools=READ_TOOLS)

    def _tool(self, tool: str, args: dict[str, Any] | None = None) -> Any:
        return _decode(self._client.call(tool, args or {}))

    # -- category methods --------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        """Check the login and server by listing indices; returns {ok, detail}. Never raises."""
        try:
            self._client.call("ListIndexTool", {})
            return {"ok": True, "detail": {"server": "opensearch-mcp"}}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": str(exc)[:300]}

    def build_search_body(self, scope: Scope, query: str, since: datetime | None, until: datetime | None,
                          limit: int) -> dict[str, Any]:
        time_field = scope.get("time_field", "@timestamp")
        must: list[dict[str, Any]] = []
        if query and query.strip() not in ("", "*"):
            must.append({"query_string": {"query": query}})
        filters: list[dict[str, Any]] = list(scope.get("filters") or [])
        if since or until:
            rng: dict[str, str] = {}
            if since:
                rng["gte"] = _iso(since)
            if until:
                rng["lte"] = _iso(until)
            filters.append({"range": {time_field: rng}})
        return {
            "size": limit,
            "sort": [{scope.get("sort_field", time_field): {"order": "desc", "unmapped_type": "date"}}],
            "query": {"bool": {"must": must or [{"match_all": {}}], "filter": filters}},
        }

    def search(self, scope: Scope, query: str, since: datetime | None = None, until: datetime | None = None,
               limit: int = 100) -> list[dict[str, Any]]:
        index = scope.get("index") or scope.get("index_pattern")
        if not index:
            raise ValueError("scope has no 'index' (index pattern); use raw_query to target indices directly")
        res = self.raw_query(self.build_search_body(scope, query, since, until, limit), index)
        if not isinstance(res, dict):
            raise Unavailable("unexpected search reply from the OpenSearch MCP server")
        return [{"_index": h.get("_index"), "_id": h.get("_id"), **(h.get("_source") or {})}
                for h in (res.get("hits") or {}).get("hits", [])]

    def raw_query(self, body: dict[str, Any], index: str | None = None) -> Any:
        """Any search body (aggregations, search_after, _source filtering) via SearchIndexTool."""
        args: dict[str, Any] = {"query": body}
        if index:
            args["index"] = index
        return self._tool("SearchIndexTool", args)

    def raw(self, tool: str, args: dict[str, Any] | None = None) -> Any:
        """Any read-only MCP tool by name with free-form args; other tools raise PermissionError."""
        return self._tool(tool, args)

    def list_indices(self, pattern: str | None = None) -> Any:
        return self._tool("ListIndexTool", {"index": pattern} if pattern else {})

    def list_index_patterns(self) -> Any:
        return self._tool("ListIndexPatternsTool")

    def get_mapping(self, index: str) -> Any:
        return self._tool("IndexMappingTool", {"index": index})

    def count(self, index: str, body: dict[str, Any] | None = None) -> Any:
        args: dict[str, Any] = {"index": index}
        if body:
            args["query"] = body
        return self._tool("CountTool", args)
