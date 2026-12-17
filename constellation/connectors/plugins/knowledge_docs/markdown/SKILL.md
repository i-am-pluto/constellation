# Subtype skill: knowledge_docs / markdown

Markdown files in a local git checkout (or plain directory). Guidance, not a fence: use `raw` for anything else.

## Auth and endpoint
- `endpoint_ref` is the NAME of an env var whose value is the repo/docs root directory. No credentials needed.
- Edge scope keys (all optional): `path` (sub-directory under the root), `globs` (default `["**/*.md", "**/*.markdown"]`).
- All paths are relative to the root; anything resolving outside the root is rejected.

## Methods
- `list_docs(scope, prefix="")` -> `[{ref, title, size}]` (title = first `# ` heading).
- `read(scope, doc_ref)`; `last_updated(scope, doc_ref)` -> git commit time if the file is tracked, else file mtime (UTC).
- `search(scope, query)` -> case-insensitive substring hits `[{ref, line, text}]`.
- `draft_update(scope, doc_ref, graph_facts)` -> proposed text. Replaces (or appends) the block between
  `<!-- constellation:begin -->` and `<!-- constellation:end -->`; the rest of the file is untouched. Writes nothing.
- `write(scope, doc_ref, text, confirm=False)` writes only with `confirm=True` (user approved).
- `raw(request)`: `{"op": "glob", "pattern"}`, `{"op": "read", "path"}`, `{"op": "grep", "pattern", "glob"}` (regex),
  `{"op": "git", "args": [...]}` (read-only subcommands: log, show, blame, diff, ls-files, status, rev-parse, grep, shortlog).

## Recipes and pitfalls
- Ownership: `raw` read `CODEOWNERS` or `.github/CODEOWNERS`; `grep` for `^## (Owners|Team|Contacts)`.
- ADRs: `list_docs(prefix="docs/adr")`; status is usually a `Status:` line near the top.
- Freshness: `raw git log -1 --format=%cI -- <path>`; a shallow clone may give wrong dates.
- `scripts/doc_freshness.py <root>` prints docs sorted by last change (run it via the generic script tool).
- Non-UTF-8 files are read with replacement characters; large generated docs may dominate search results.
