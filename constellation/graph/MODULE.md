# graph

What we know about the software estate: the typed graph, links between applications, and the scanners.

**Edit this when you** change what is stored about applications or how it is discovered.
**Start at** `model/models.py` and `model/service.py`.

Parts, each with its own `MODULE.md`: `links/`, `model/`, `scanners/`.

## Exposes
- `links.service.KINDS` — the kinds of link between applications
- `links.service.add_link` — write one link between two applications
- `links.service.link_calls` — draw the links the scanned code states outright
- `links.service.neighbour_apps` — applications one hop away
- `links.service.outbound_calls` — HTTP calls the scanners saw, by application
- `links.service.peers` — the other ends of an application's interfaces
- `model.dependencies.get_graph_service` — dependency: the app's GraphService
- `model.exceptions.GraphValidationError` — error: the write breaks a graph rule
- `model.migrate.run_migrations` — apply every SQL migration
- `model.models.Edge` — a relationship between two nodes
- `model.models.EdgeType` — the built-in edge type names
- `model.models.LOW_CONFIDENCE` — the confidence below which a fact is shown as doubtful
- `model.models.Node` — a thing in the graph
- `model.models.NodeType` — the built-in node type names
- `model.models.SOURCE_RE` — the shape of a valid fact source
- `model.models.edge_id` — the id of an edge from its type and ends
- `model.models.user_source` — source string for a person's fact
- `model.pages.router` — HTML pages
- `model.privacy.GraphGrantStore` — who may read private vendors, stored as a user fact
- `model.queries.low_confidence` — facts below a confidence threshold
- `model.queries.nodes_missing_edge` — nodes lacking a required edge
- `model.routes.router` — JSON API routes
- `model.service.GraphService` — every read and write of the graph, with the merge rules
- `model.store.PostgresGraphStore` — raw graph persistence: rows, type registry, code facts, event history
- `scanners.backstage.routes.router` — catalog-info.yaml routes
- `scanners.importer.canonical_slug` — the slug of a name
- `scanners.importer.import_scan` — write a scan result into the graph
- `scanners.incremental.IncrementalCache` — which files changed since the last scan
- `scanners.models.RepoContext` — the checkout a scanner reads
- `scanners.registry.ScannerRegistry` — the set of scanners
- `scanners.registry.discover` — find every scanner
- `scanners.store.PostgresScanStateStore` — the scan cache in Postgres
