# graph

The typed graph of applications and everything around them. The only code that touches graph tables.

## Exposes
- `dependencies.get_graph_service` — dependency: the app's GraphService
- `edge_type_registry.EDGE_TYPE_REGISTRY` — the built-in edge types and their allowed ends
- `exceptions.GraphValidationError` — error: the write breaks a graph rule
- `migrate.run_migrations` — apply every SQL migration
- `models.CodeFact` — a fact about code (file, symbol, call)
- `models.Edge` — a relationship between two nodes
- `models.EdgeType` — the built-in edge type names
- `models.LOW_CONFIDENCE` — the confidence below which a fact is shown as doubtful
- `models.Node` — a thing in the graph
- `models.NodeType` — the built-in node type names
- `models.SOURCE_RE` — the shape of a valid fact source
- `models.edge_id` — the id of an edge from its type and ends
- `models.scanner_source` — source string for a scanner fact
- `models.source_rank` — which of two sources wins
- `models.user_source` — source string for a person's fact
- `pages.router` — HTML pages
- `privacy.GraphGrantStore` — who may read private vendors, stored as a user fact
- `queries.low_confidence` — facts below a confidence threshold
- `queries.nodes_missing_edge` — nodes lacking a required edge
- `routes.router` — JSON API routes
- `service.GraphService` — every read and write of the graph, with the merge rules
- `store.PostgresGraphStore` — raw graph persistence: rows, type registry, code facts, event history

## Uses
- none

## Owns
- route `/api/nodes*`, `/api/edges*`, `/api/graph`, `/api/applications/{app_id}/neighborhood`, `/api/types`, `/api/search`, `/api/edge-types`, `GET /graph`
- env `CONSTELLATION_AGENT_TOKEN`
- route `/api/nodes*`, `/api/edges*`, `/api/graph`, `/api/applications/{app_id}/neighborhood`, `/api/types`, `/api/search`, `/api/edge-types`, `GET /graph`
- env `CONSTELLATION_AGENT_TOKEN`
- table `nodes`, `edges`, `node_types`, `edge_types`, `edge_type_pairs`, `code_facts`, `graph_events`
- files `graph/migrations/` (the schema of every table)
