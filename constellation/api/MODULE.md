# api

The HTTP server: it wires every module together, serves the JSON API and renders the pages. Nothing imports it.

## Exposes
- none

## Uses
- `agents.chat`: `pages.router`, `proposals.ProposalService`, `routes.router`
- `agents.loops`: `lifespan.schedule_loops`, `pages.router`, `routes.router`, `store.LoopStore`
- `agents.onboarding`: `chat_scan.start_scan_callback`, `routes.router`
- `agents.questions`: `routes.router`, `service.QuestionService`
- `agents.runs`: `builtin.ensure_builtins`, `routes.router`, `store.AgentStore`
- `agents.sessions`: `jobs.JobStore`, `pages.router`, `routes.router`, `store.PostgresEventLog`
- `agents.tools`: `models.ToolServices`, `run_tokens.RunTokens`, `server.mount_tools`
- `board`: `pages.router`, `routes.router`
- `graph.model`: `migrate.run_migrations`, `pages.router`, `routes.router`, `service.GraphService`, `store.PostgresGraphStore`
- `graph.scanners`: `backstage.routes.router`
- `harness.directories`: `routes.router`
- `harness.runtime`: `select.runtime_from_env`
- `harness.vendors`: `oauth_routes.router`, `pages.router`, `routes.router`, `store.VendorStore`
- `shared`: `config.allowed_hosts`, `config.get_settings`
- `ui.apps`: `pages.router`
- `ui.web`: `words.ago`, `words.sure`

## Owns
- route `GET /`, `GET /api/health`, `/static`
