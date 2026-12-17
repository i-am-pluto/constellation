# Code-graph adapter: real run (T103)

Tool: `code-review-graph` 2.4.0.1 (PyPI), `graph.db` metadata `schema_version` = `15`.

## Install
```
python3 -m venv /tmp/crgvenv
/tmp/crgvenv/bin/pip install --index-url http://nexus.ia55.net/repository/pypi-all/simple --trusted-host nexus.ia55.net code-review-graph
```
Mirror values come from `.env` (PIP_INDEX_URL, PIP_TRUSTED_HOST). The mirror was needed as configured; no CA bundle
was required over plain HTTP. Install took more than 2 minutes (tree-sitter-language-pack etc.); core deps only, no torch.

## Manual run
`code-review-graph build --data-dir /tmp/crgrun/data --skip-flows -q` in `fixtures/sample-app`: exit 0, 0.7 s.
Scrubbed dump (paths rewritten, nothing else): `tests/scanners/adapters/fixtures/real/crg-2.4.0.1-sample-app.json`.

## What the tool returned
46 nodes, 48 edges. Node kinds: `File` (5), `Class` (1), `Function` (3), plus `YamlPath` (22) and `JsonPath` (5) for
YAML/JSON files. Edge kinds: `CONTAINS`, `IMPORTS_FROM` (2), `CALLS` (5). Tiers: `EXTRACTED` (conf 1.0) and `UNRESOLVED` (0.2).
All paths and qualified names are absolute; qualified names are `<abs file>::Class.method`. Unresolved targets are bare
names (`post`, `fetch`, `Flask`, `json`, `requests`, `flask`).

## Adapter through the scanner interface
Before fixes: `unknown crg schema version '15'`, empty result (the guessed allow-list only held the fixture value), and
the tool left `fixtures/sample-app/.code-review-graph/.gitignore` inside the scanned repo despite `--data-dir`.
After fixes: 0.74 s, no warnings, 16 code_facts, all with source `scanner:crg+tool:code-review-graph`:
file 5, symbol 4, call 5, import 2. Real CRG guesses that held: table/column names, `metadata.schema_version` key,
`confidence_tier`, CLI flags. Fixes: allow `15`; map `UNRESOLVED` tier explicitly; remove the tool's `.code-review-graph`
dir from the repo after build when it did not exist before. Ids, `CONF_*` rules (extracted 0.9, unresolved 0.4 capped by
the tool's own confidence) unchanged. `YamlPath`/`JsonPath`/`CONTAINS` are ignored.

## Versus tree-sitter scanner (same repo)
| | tree-sitter | crg |
|---|---|---|
| symbols | 4 | 4 (same keys) |
| calls | 5 | 5, one resolved (`pay -> notify`), four unresolved bare names (conf 0.2) |
| imports | 2 | 2 (conf 0.4, unresolved: external packages) |
| file facts | 0 | 5 (incl. yaml/json) |
| http_call / routes | 2 | 0 |
Call targets are less precise in crg (`post` vs `requests.post`); it adds nothing the tree-sitter scanner lacks except
file facts. Cross-service edges still come only from tree-sitter.

## Not verified
Incremental `update`, large repos, `--enrich`, other languages, other schema versions, concurrent builds.
