# agent.run

One recorded, capped run of a named agent: its instructions, turn and cost limits, transcript and history.

**Edit this when you** change limits, what is kept of a run, or the `/api/agents` routes.
**Start at** `runner.py::run_agent`.

## Exposes
- `dependencies.get_agent_store` — dependency: the agent store
- `models.AgentDef` — an agent: prompt, turn and budget caps
- `routes.router` — JSON API routes
- `runner.run_agent` — one capped, recorded harness run of an agent
- `store.AgentStore` — agent definitions and runs in Postgres; `fail_running` closes cut-off runs
- `transcripts.list_transcript` — the stored transcript of a run

## Uses
- `agent.harness`: `dependencies.get_harness_runtime`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `ports.EventCallback`, `models.ToolRef`, `ports.HarnessRuntime`
- `shared`: `redaction.scrub_obj`

## Owns
- route `/api/agents*` (with the transcript of a run)
- table `agent_defs`, `agent_runs`, `run_transcripts`
