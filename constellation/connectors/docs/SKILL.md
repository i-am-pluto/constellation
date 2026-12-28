---
name: docs
description: How to find and use an application's documentation (wikis, Markdown, ADRs, runbooks) through any docs vendor.
---

# Docs

You reach this through a `documented_in` edge. Layers guide you, in this order: the node skill, this skill
(what docs are for and how to work), the subtype and vendor skills (how the tool behaves), and the connector
with the edge's **connection info** (which space, page ids, paths or labels belong to this application). The
connection info wins over guesses.

## Where things usually live
- Architecture: `README.md`, `ARCHITECTURE.md`, `docs/architecture/`, design pages, diagram sources.
- Decisions (ADRs): `docs/adr/`, `docs/decisions/`, pages titled "ADR-0007 ..."; the status is near the top.
- Runbooks and on-call: `runbooks/`, `docs/oncall/`, `OPERATIONS.md`, a "Runbooks" page tree.
- Ownership: `CODEOWNERS`, `catalog-info.yaml`, a "Team" or "Contacts" section.

## How to work
1. Start where the connection info points (page id, space, path). Search more widely only when it says nothing.
2. Check when a doc was last updated before trusting it; stale docs are weak evidence.
3. Use what you read to confirm or suggest graph facts (owners, dependencies, runbooks). Say which page said so.
4. Writing a doc is a vendor write: propose it, with the full text, and let the person accept it.
5. Never copy secrets or personal data from docs into the graph or the chat.
