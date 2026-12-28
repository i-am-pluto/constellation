# agents

Agent definitions and their recorded, capped runs.

## Exposes
- `builtin.ensure_builtins` — register the agents that ship with Constellation
- `dependencies.get_agent_store` — dependency: the agent store
- `models.AgentDef` — an agent: prompt, turn and budget caps
- `routes.router` — JSON API routes
- `runner.run_agent` — one capped, recorded harness run of an agent
- `store.AgentStore` — agent definitions and runs in Postgres; `fail_running` closes cut-off runs

## Uses
- `config`: `get_settings`
- `graph`: `migrate.run_migrations`
- `harness`: `dependencies.get_harness_runtime`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `ports.EventCallback`, `ports.HarnessRuntime`, `transcripts.PostgresTranscriptSink`, `transcripts.list_transcript`, `transcripts.truncate_text`

## Owns
- route `/api/agents*` (with the transcript of a run)
- route `/api/agents*` (with the transcript of a run)
- table `agent_defs`, `agent_runs`
