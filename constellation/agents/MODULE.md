# agents

Agent definitions and their recorded, capped runs.

## Exposes
- `builtin.ensure_builtins` — register the agents that ship with Constellation
- `models.AgentDef` — an agent: prompt, turn and budget caps
- `runner.AgentDisabled` — error: the agent is switched off
- `runner.AgentNotFound` — error: no agent under that key
- `runner.run_agent` — one capped, recorded harness run of an agent
- `store.AgentRun` — the record of one run
- `store.AgentStore` — agent definitions and runs in Postgres; `fail_running` closes cut-off runs
- `store.agent_key` — the storage key of an agent definition

## Uses
- `harness`: `base.EventCallback`, `base.HarnessRuntime`, `base.RunEvent`, `base.RunRequest`, `base.RunResult`, `transcripts.PostgresTranscriptSink`, `transcripts.truncate_text`

## Owns
- table `agent_defs`, `agent_runs`
