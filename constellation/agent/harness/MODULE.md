# agent.harness

The adapters to the programs that drive a model (the harness): today Claude Code and the Claude SDK. Only this code knows how Claude names tools or words its errors.

**Edit this when you** add another harness, or one changed its command line or output.
**Start at** `ports.py` (the interface), `models.py` (request, events, result), then `claude_code.py`.

## Exposes
- `dependencies.get_harness_runtime` — dependency: the harness runtime
- `models.Readiness` — whether a runtime can run, and why not
- `models.RunEvent` — one streamed event of a run
- `models.RunRequest` — what one run is given: prompts, servers, tool permissions
- `models.RunResult` — how a run ended
- `models.ToolRef` — one tool by server and name, however a harness spells it
- `ports.EventCallback` — the type of a run event listener
- `ports.HarnessRuntime` — the interface every model runtime implements
- `select.runtime_from_env` — the runtime named by `CONSTELLATION_HARNESS`

## Uses
- `shared`: `config.child_env`, `config.is_server_secret`, `redaction.scrub`

## Owns
- env `CONSTELLATION_HARNESS`, `CONSTELLATION_CLAUDE_BIN`, `ANTHROPIC_*`, `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`
- files temporary run folders `constellation-run-*`
