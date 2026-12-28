# loops

Scheduled agents that read and report; and the check a proposed plan passes.

## Exposes
- `runner.LoopRunner` — one run of a loop, one agent run per application
- `scheduler.Scheduler` — starts due loops and recovers cut-off ones
- `store.Loop` — a scheduled agent
- `store.LoopStore` — loops and reports in Postgres; `check_plan` and `apply_plan` for proposed plans

## Uses
- `agents`: `models.AgentDef`, `runner.run_agent`
- `graph`: `privacy.GraphGrantStore`
- `harness`: `base.RunEvent`, `base.RunRequest`
- `redaction`: `new_id`, `scrub`, `scrub_obj`
- `sessions`: `models.EventType`
- `tools`: `assembly.run_assembly`, `catalog.CONSTELLATION_SERVER_PREFIX`, `catalog.call_summary`, `catalog.short_tool_name`, `run_tokens.RunContext`, `server.run_access`

## Owns
- table `loops`, `loop_reports`
