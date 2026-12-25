---
name: markdown-docs
description: Using the markdown tools (markdown_list, markdown_read, markdown_search, markdown_last_updated, markdown_draft_update, markdown_write).
---

# Markdown docs tools

Docs in a folder under `DOCS_ROOT`. The connection info gives the sub-folder or files for this application;
pass them as `path` or `prefix`.

- `markdown_list(path, prefix)` lists docs with titles; `markdown_read(ref)`; `markdown_search(query, path)`.
- `markdown_grep(pattern, glob)` for regular expressions; `markdown_history(ref)` for the commits that touched a document.
- `markdown_last_updated(ref)` uses git history when there is one: check it before trusting a doc.
- To update a doc: `markdown_draft_update(ref, facts)` gives the new text without writing; then propose
  `markdown_write(ref, text)` with that text.
