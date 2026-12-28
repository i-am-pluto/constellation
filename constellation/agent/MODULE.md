# agent

Runs an AI agent: give it instructions, a prompt and the tools it may use, get back a stream of events and a result. It knows nothing about graphs, chats or vendors and imports only `shared`.

**Edit this when you** change how a model is called, limited or recorded.
**Start at** `harness/models.py` (what a run is asked and what it returns), then `run/runner.py`.

Parts, each with its own `MODULE.md`: `harness/`, `run/`.

## Exposes
- `harness.dependencies.get_harness_runtime` — dependency: the harness runtime
- `harness.models.Readiness` — whether a runtime can run, and why not
- `harness.models.RunEvent` — one streamed event of a run
- `harness.models.RunRequest` — what one run is given: prompts, servers, tool permissions
- `harness.models.RunResult` — how a run ended
- `harness.models.ToolRef` — one tool by server and name, however a harness spells it
- `harness.ports.EventCallback` — the type of a run event listener
- `harness.ports.HarnessRuntime` — the interface every model runtime implements
- `harness.select.runtime_from_env` — the runtime named by `CONSTELLATION_HARNESS`
- `run.dependencies.get_agent_store` — dependency: the agent store
- `run.models.AgentDef` — an agent: prompt, turn and budget caps
- `run.routes.router` — JSON API routes
- `run.runner.run_agent` — one capped, recorded run of an agent
- `run.store.AgentStore` — agent definitions and runs in Postgres; `fail_running` closes cut-off runs
- `run.transcripts.list_transcript` — the stored transcript of a run
