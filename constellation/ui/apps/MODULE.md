# ui.apps

The application pages: every application with its gaps, and one application in detail.

**Edit this when you** change those pages.
**Start at** `pages.py`.

## Exposes
- `pages.router` — HTML pages

## Uses
- `workflows.sessions`: `jobs.JobStore`
- `graph.links`: `service.peers`
- `graph.model`: `dependencies.get_graph_service`, `models.Edge`, `models.EdgeType`, `models.LOW_CONFIDENCE`, `models.Node`, `models.NodeType`, `service.GraphService`
- `shared`: `config.get_settings`

## Owns
- route `GET /apps*`, `/fragments/apps/session`
