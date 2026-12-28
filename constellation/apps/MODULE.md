# apps

The application pages: every application with its gaps, and one application in detail.

## Exposes
- `pages.router` — HTML pages

## Uses
- `config`: `get_settings`
- `graph`: `dependencies.get_graph_service`, `models.Edge`, `models.EdgeType`, `models.LOW_CONFIDENCE`, `models.Node`, `models.NodeType`, `service.GraphService`
- `links`: `peers`
- `sessions`: `jobs.JobStore`

## Owns
- route `GET /apps*`, `/fragments/apps/session`
