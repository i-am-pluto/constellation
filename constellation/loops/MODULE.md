# loops

Scheduled agents that read and report; and the check a proposed plan passes.

## Exposes
- `lifespan.schedule_loops` — run the loop scheduler for as long as the app is up
- `pages.router` — HTML pages
- `routes.router` — JSON API routes
- `store.LoopStore` — loops and reports in Postgres; `check_plan` and `apply_plan` for proposed plans

## Uses
- `agents`: `models.AgentDef`, `runner.run_agent`
- `graph`: `privacy.GraphGrantStore`
- `harness`: `models.RunEvent`, `models.RunRequest`, `models.RunResult`
- `redaction`: `new_id`, `scrub`, `scrub_obj`
- `sessions`: `models.EventType`
- `tools`: `assembly.run_assembly`, `catalog.CONSTELLATION_SERVER_PREFIX`, `catalog.call_summary`, `catalog.short_tool_name`, `dependencies.get_base_url`, `models.RunContext`, `server.run_access`

## Owns
- route `/api/loops*`, `GET /loops*`
- route `/api/loops*`, `GET /loops*`
- table `loops`, `loop_reports`
