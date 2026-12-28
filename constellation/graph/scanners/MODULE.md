# graph.scanners

Deterministic scanners of a repository, and the import of their results. No model is involved.

**Edit this when you** teach Constellation to read another file format.
**Start at** `registry.py`, then `walker.py` and `importer.py`.

## Exposes
- `backstage.routes.router` — catalog-info.yaml routes
- `importer.canonical_slug` — the slug of a name
- `importer.import_scan` — write a scan result into the graph
- `incremental.IncrementalCache` — which files changed since the last scan
- `models.RepoContext` — the checkout a scanner reads
- `registry.ScannerRegistry` — the set of scanners
- `registry.discover` — find every scanner
- `store.PostgresScanStateStore` — the scan cache in Postgres

## Uses
- `graph.model`: `dependencies.get_graph_service`, `edge_type_registry.EDGE_TYPE_REGISTRY`, `exceptions.GraphValidationError`, `models.CodeFact`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.scanner_source`, `models.source_rank`, `service.GraphService`
- `shared`: `config.org_email_domains`

## Owns
- route `/api/backstage/*`
- table `scan_state`
