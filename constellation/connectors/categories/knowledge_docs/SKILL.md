# Category skill: knowledge_docs

Guidance, not a fence. Use `raw` whenever the typed methods are not enough.

Interface (scope first): `list_docs(scope, prefix)`, `read(scope, doc_ref)`, `last_updated(scope, doc_ref)`,
`search(scope, query)`, `draft_update(scope, doc_ref, graph_facts)`, `raw(request)`.

## Where things usually live
- Architecture notes: `README.md`, `ARCHITECTURE.md`, `docs/architecture/`, `docs/design/`, C4/diagram sources.
- ADRs: `docs/adr/`, `docs/decisions/`, `adr/` (files like `0007-use-queue.md`; status line near the top).
- Runbooks / on-call: `runbooks/`, `docs/runbooks/`, `docs/oncall/`, `OPERATIONS.md`.
- Ownership: `CODEOWNERS`, `OWNERS`, `catalog-info.yaml`, a "Team" or "Contacts" section in the README.
- Wikis (Confluence-style tools) hold the same material under spaces and page trees; look for the same names.

## How to work
1. Use the app's edge scope (path prefix, space, labels) to narrow, then `list_docs` and `search`.
2. As a source: read docs to confirm or discover graph facts (owners, dependencies, runbook links). Record the
   doc as a `document` node with `documented_in` / `owned_by` edges; confidence reflects how explicit the doc is.
3. Check `last_updated` before trusting a doc; stale docs lower confidence.
4. As a target: call `draft_update` to get proposed text, show it to the user, and write only after an explicit
   user confirm. Never write without it.
5. Never copy secrets, personal data or client investment data from docs into the graph.
