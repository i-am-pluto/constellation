# Task tracking (category skill)

Use a task tracker to find, read, create and update work items (tickets, issues) for an application.

## Interface
- `search(scope, query, limit)`: free-form search in the tool's own query language.
- `get(scope, key)`: one item with fields and recent comments.
- `create(scope, title, body, confirm=True, **fields)`, `update(scope, key, confirm=True, **fields)`, `comment(scope, key, body, confirm=True)`.
- `raw(request)`: full tool API access. Use it for anything the typed methods do not cover.

## Scope
The Application->Connector edge props carry the project/board (and optionally a default filter). Methods take it as `scope`; never hardcode it. Read the subtype skill for exact key names.

## How to work
1. Read first: search for existing items before creating one, to avoid duplicates.
2. Writes (create, update, comment) are refused unless `confirm=True`. Pass it only when the user or the task clearly asked for the write; state what you will write first.
3. Keep text factual and short: what, why, link to evidence. Never put secrets, credentials, personal data or client investment data into titles, bodies or comments.
4. Report item keys back so they can be linked (`tracked_in` edge from application/repository/task to the connector).

These skills guide; they do not restrict. If the default path does not fit, use `search` with a different query or `raw`.
