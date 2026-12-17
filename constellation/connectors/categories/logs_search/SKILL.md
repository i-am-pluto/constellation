# Category: logs_search

Find what an application logged. This is guidance, not a fence: you may widen the search, query other
indices or streams, or use the raw method for anything the helper cannot express.

## Interface
- `search(scope, query, since=None, until=None, limit=100)`: default path. `scope` is the
  Application->Connector edge props (index pattern, extra filters). Returns a list of log records (dicts).
- `raw_query(body, index=None)`: send any native query to the backend, unrestricted.

## How to work
1. Start from the app's scope (index pattern, filters) on the edge, but do not stay inside it if the
   evidence points elsewhere (another service, a gateway, a different time window).
2. Discover before guessing: list indices and read field mappings first; field names differ per backend.
3. Always bound the time range. Begin narrow (last 15-60 minutes around the event), widen stepwise.
4. Prefer error/warn levels first, then pivot on a correlation id (request, trace, job) across services.
5. Count/aggregate before pulling many documents; cap `limit`.
6. Log lines can contain secrets or personal data: never copy them verbatim into the graph, tasks or
   messages; summarise, and run text through the redaction helper first.
7. Then read the subtype skill for the tool's specifics.
