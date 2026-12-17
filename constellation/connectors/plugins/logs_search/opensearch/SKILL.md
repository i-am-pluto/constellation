# Subtype: opensearch (logs_search)

Guidance for OpenSearch/Elasticsearch-style log clusters. It is a starting point, not a fence: use any
index, any query DSL, any REST endpoint the credentials allow.

## Auth and endpoint
- Goes through a remote OpenSearch MCP server (URL from the env var named by `endpoint_ref`) with the login Claude Code already holds (credential entry `plugin:opensearch:opensearch|...`, read fresh per call, never stored or refreshed). The connector node's `endpoint_ref` is only a label; an env var of that name may override the URL.
- An expired or missing login raises `Unavailable` telling the user to re-authenticate in Claude Code. In a container the credential file must be mounted read-only (`CONSTELLATION_MCP_CREDENTIALS`).
- Read-only: only `ListIndexTool`, `SearchIndexTool`, `CountTool`, `IndexMappingTool`, `ListIndexPatternsTool` are reachable. Anything else raises `PermissionError`.
- `verify()` lists indices and reports ok or the reason; it never raises.

## Scope (Application->Connector edge props)
`index` (pattern, e.g. `myapp-logs-*`), optional `time_field` (default `@timestamp`), `filters` (list of native bool-filter clauses, e.g. namespace or container terms), optional `sort_field`.

## Methods
- `search(scope, query, since, until, limit)`: Lucene `query_string` query (`level:ERROR AND message:"timeout"`) AND-ed with scope filters and a time range, newest first, via `SearchIndexTool`. Each hit is `_source` plus `_index` and `_id`.
- `raw_query(body, index=None)`: any search body (aggregations, `track_total_hits`, `search_after`, `_source` filtering, multi-index patterns).
- `raw(tool, args)`: any allowlisted tool by name with free-form args.
- `list_indices(pattern)`, `list_index_patterns()`, `get_mapping(index)`, `count(index, body)`: discovery shortcuts. `scripts/list_indices.sh [pattern]` does the same from a shell.

## Recipes
- Discover: list indices for the app prefix, then read `_mapping` to learn field names (`level` vs `log.level`, `message` vs `log`, `kubernetes.namespace_name`, `trace.id`).
- Errors in last hour: `search(scope, "level:(ERROR OR FATAL)", since=now-1h)`.
- Volume over time: `raw_query({"size":0,"aggs":{"t":{"date_histogram":{"field":"@timestamp","fixed_interval":"5m"}}}}, index)`.
- Top error messages: terms aggregation on a keyword field (often `message.keyword`) with a level filter.
- Follow a request: take a correlation id from one hit and search it with a wider index pattern (`*-logs-*`) across services.

## Pitfalls
- Indices are often daily and retention is short (about a week); an empty result for old dates may mean the data is gone, not that nothing happened.
- Text fields cannot be aggregated; use the `.keyword` sub-field. Check the mapping.
- Unbounded wildcards and large `size` are slow; the default window should be narrow. Max `size` is typically 10000; use `search_after` beyond that.
- Timestamps are UTC; `search` sends ISO-8601 Z values.
- Hits may contain tokens or personal data. Summarise, do not paste verbatim, and scrub before storing.
