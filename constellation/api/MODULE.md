# api

The HTTP server: it builds every service, serves the JSON API and renders the pages. Nothing imports it.

**Edit this when you** add a router or a shared service.
**Start at** `app.py`, then `wiring.py` and `routers.py`.

## Exposes
- none

## Uses
- `workflows.chat`: `pages.router`, `proposals.ProposalService`, `routes.router`
- `workflows.loops`: `lifespan.schedule_loops`, `pages.router`, `routes.router`, `store.LoopStore`
- `workflows.onboarding`: `builtin.ensure_builtins`, `chat_scan.start_scan_callback`, `routes.router`
- `workflows.questions`: `routes.router`, `service.QuestionService`
- `agent.run`: `routes.router`, `store.AgentStore`
- `workflows.sessions`: `jobs.JobStore`, `pages.router`, `routes.router`, `store.PostgresEventLog`
- `workflows.tools`: `models.ToolServices`, `run_tokens.RunTokens`, `server.mount_tools`
- `board`: `pages.router`, `routes.router`
- `graph.model`: `migrate.run_migrations`, `pages.router`, `routes.router`, `service.GraphService`, `store.PostgresGraphStore`
- `graph.scanners`: `backstage.routes.router`
- `integrations.directories`: `routes.router`
- `agent.harness`: `select.runtime_from_env`
- `integrations.vendors`: `oauth_routes.router`, `pages.router`, `routes.router`, `store.VendorStore`
- `shared`: `config.allowed_hosts`, `config.get_settings`
- `ui.apps`: `pages.router`
- `ui.web`: `words.ago`, `words.sure`

## Owns
- route `GET /`, `GET /api/health`, `/static`
