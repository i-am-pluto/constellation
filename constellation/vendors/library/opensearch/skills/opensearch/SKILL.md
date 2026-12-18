---
name: opensearch
description: Using the opensearch tools (opensearch_search, opensearch_query, opensearch_indices, opensearch_mapping, opensearch_count).
---

# OpenSearch tools

Read-only. Take the index pattern and the fields that identify the application from the edge's connection info.

- `opensearch_indices(pattern)` and `opensearch_mapping(index)` first: field names differ (`level` vs
  `log.level`, `message` vs `log`, `kubernetes.namespace_name`).
- `opensearch_search(index, query, since, until, limit, time_field, filters)`: Lucene query
  (`level:ERROR AND message:"timeout"`) with term filters and a time window, newest first.
- `opensearch_query(index, body)`: any `_search` body. Volume over time:
  `{"size":0,"aggs":{"t":{"date_histogram":{"field":"@timestamp","fixed_interval":"5m"}}}}`.
  Top messages: a terms aggregation on a keyword field (often `message.keyword`).
- `opensearch_count(index, body)` before pulling many hits. Timestamps are UTC.
