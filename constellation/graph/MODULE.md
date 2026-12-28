# graph

The typed graph of applications and everything around them. The only code that touches graph tables.

## Exposes
- `migrate.run_migrations` — apply every SQL migration
- `models.CodeFact` — a fact about code (file, symbol, call)
- `models.EDGE_TYPE_REGISTRY` — the built-in edge types and their allowed ends
- `models.Edge` — a relationship between two nodes
- `models.EdgeType` — the built-in edge type names
- `models.Node` — a thing in the graph
- `models.NodeType` — the built-in node type names
- `models.SOURCE_RE` — the shape of a valid fact source
- `models.edge_id` — the id of an edge from its type and ends
- `models.scanner_source` — source string for a scanner fact
- `models.source_rank` — which of two sources wins
- `models.user_source` — source string for a person's fact
- `privacy.GraphGrantStore` — who may read private vendors, stored as a user fact
- `queries.low_confidence` — facts below a confidence threshold
- `queries.nodes_missing_edge` — nodes lacking a required edge
- `service.GraphService` — every read and write of the graph, with the merge rules
- `service.GraphValidationError` — error: the write breaks a graph rule
- `store.PostgresGraphStore` — raw graph persistence: rows, type registry, code facts, event history

## Uses
- none

## Owns
- table `nodes`, `edges`, `node_types`, `edge_types`, `edge_type_pairs`, `code_facts`, `graph_events`
- files `graph/migrations/` (the schema of every table)
