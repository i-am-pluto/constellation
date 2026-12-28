---
name: logs
description: How to search an application's logs (OpenSearch, Elasticsearch, Datadog, Grafana Loki) without guessing.
---

# Logs

You reach this through a `logs_in` edge. The edge's **connection info** names the index pattern or stream,
the fields that identify this application (namespace, service, container) and its usual log fields.

## How to work
1. Discover before guessing: list indices and read the mapping; field names differ per setup.
2. Always bound the time: start with 15 to 60 minutes around the event, widen step by step.
3. Errors and warnings first, then follow a correlation id (request, trace, job) across services.
4. Count or aggregate before pulling many documents; keep result sizes small.
5. Indices are often daily with short retention: an empty old window may mean the data is gone.
6. Log lines can hold secrets or personal data: summarise, never paste them into the graph.
