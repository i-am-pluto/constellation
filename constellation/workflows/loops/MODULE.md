# workflows.loops

Scheduled agents that read and report while nobody is there.

**Edit this when you** change scheduling, reports or what an unattended run may do.
**Start at** `runner.py`, then `scheduler.py`.

## Exposes
- `lifespan.schedule_loops` — run the loop scheduler for as long as the app is up
- `pages.router` — HTML pages
- `routes.router` — JSON API routes
- `store.LoopStore` — loops and reports in Postgres; `check_plan` and `apply_plan` for proposed plans

## Uses
- `agent.run`: `models.AgentDef`, `runner.run_agent`
- `workflows.sessions`: `models.EventType`
- `workflows.tools`: `assembly.run_assembly`, `catalog.CONSTELLATION_SERVER`, `catalog.call_summary`, `catalog.short_tool_name`, `dependencies.get_base_url`, `models.RunContext`, `server.run_access`
- `graph.model`: `privacy.GraphGrantStore`
- `agent.harness`: `models.RunEvent`, `models.RunRequest`, `models.RunResult`
- `shared`: `redaction.new_id`, `redaction.scrub`, `redaction.scrub_obj`

## Owns
- route `/api/loops*`, `GET /loops*`
- table `loops`, `loop_reports`
