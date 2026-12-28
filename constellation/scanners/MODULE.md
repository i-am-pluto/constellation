# scanners

Deterministic scanners of a repository, and the import of their results.

## Exposes
- `backstage.generate.generate_catalog_info` — a Backstage catalog-info draft from the graph
- `base.RepoContext` — the checkout a scanner reads
- `importer.canonical_slug` — the slug of a name
- `importer.import_scan` — write a scan result into the graph
- `incremental.IncrementalCache` — which files changed since the last scan
- `incremental.PostgresScanStateStore` — the scan cache in Postgres
- `registry.ScannerRegistry` — the set of scanners
- `registry.discover` — find every scanner

## Uses
- `config`: `org_email_domains`
- `graph`: `models.CodeFact`, `models.EDGE_TYPE_REGISTRY`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.scanner_source`, `models.source_rank`, `service.GraphService`, `service.GraphValidationError`

## Owns
- table `scan_state`
