# api

The HTTP server: it wires every module together, serves the JSON API and renders the pages. Nothing imports it.

## Exposes
- none

## Uses
- `agents`: `builtin.ensure_builtins`, `routes.router`, `store.AgentStore`
- `apps`: `pages.router`
- `board`: `pages.router`, `routes.router`
- `chat`: `pages.router`, `proposals.ProposalService`, `routes.router`
- `config`: `allowed_hosts`, `get_settings`
- `directories`: `routes.router`
- `graph`: `migrate.run_migrations`, `pages.router`, `routes.router`, `service.GraphService`, `store.PostgresGraphStore`
- `harness`: `select.runtime_from_env`
- `loops`: `lifespan.schedule_loops`, `pages.router`, `routes.router`, `store.LoopStore`
- `onboarding`: `chat_scan.start_scan_callback`, `routes.router`
- `questions`: `routes.router`, `service.QuestionService`
- `scanners`: `backstage.routes.router`
- `sessions`: `jobs.JobStore`, `pages.router`, `routes.router`, `store.PostgresEventLog`
- `tools`: `models.ToolServices`, `run_tokens.RunTokens`, `server.mount_tools`
- `ui`: `words.ago`, `words.sure`
- `vendors`: `oauth_routes.router`, `pages.router`, `routes.router`, `store.VendorStore`

## Owns
- route `GET /`, `GET /api/health`, `/static`
