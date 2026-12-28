# board

The task board: tasks are graph nodes with a fixed set of status moves.

**Edit this when you** change tasks or the moves allowed.
**Start at** `transitions.py`, then `service.py`.

## Exposes
- `pages.router` — HTML pages
- `routes.router` — JSON API routes

## Uses
- `graph.model`: `dependencies.get_graph_service`, `exceptions.GraphValidationError`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `service.GraphService`
- `shared`: `redaction.scrub`

## Owns
- route `/api/tasks*`, `GET /board*`, `/board/move`
