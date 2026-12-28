# Milestone 0: spike results

Run on 2026-12-29 with omp 19.8.15, Claude Code 2.1.358, Node 24.24.0, codebase-memory-mcp 0.13.0.

| Question | Result |
| --- | --- |
| Claude Code plugin hooks load and inject context | yes (`--plugin-dir`; SessionStart output reached the model) |
| omp extension injects context, sees tool calls and cost | yes (`before_agent_start`, `tool_call`, `message_end.usage.cost.total`) |
| omp loads the extension from `--plugin-dir` | **no**. `omp plugin link` or install does load it |
| omp runs a Claude `hooks.json` | no. Two adapters are needed, as designed |
| Node runs TypeScript under `node_modules` | **no** (`ERR_UNSUPPORTED_NODE_MODULES_TYPE_STRIPPING`). Publish compiled JavaScript |
| Claude headless with plugin agent, JSON schema, budget | yes (`--agent`, `--json-schema`, `--max-budget-usd`; `total_cost_usd` in the output) |
| omp headless with schema and budget | yes (`--output-schema`, `--max-cost`, `--system-prompt`, `--tools`). No `--agent`: translate the definition |
| Usage in Claude hook payloads | no cost or tokens. Read `transcript_path`, which can lag the event |

## Graph tool on eight real repositories

pulse, hub, tijori, job-notifier, notes, agent, interview-prep, openfit. Indexing took about 6 s each.

- Cross-repo links found: **0**.
- The links these apps do have are not HTTP routes: spawning the `agent` command, a vendored brand library that
  reports to pulse, and one shared Postgres server. The tool models none of these.
- Calls to external APIs (for example Google Health in openfit) were found, mixed with calls to vendored paths.
- Today's graph has no service-to-service edges either (one `depends_on`). Its value is deployment, document and
  log edges from compose files, docs and the model.

Not tested: a real HTTP or queue microservice system; Claude Code marketplace install; blocking a tool call.

## Changes to the design

1. Link resolvers cover spawned commands, shared or vendored libraries and shared databases, not only HTTP and topics.
2. A small compose, Dockerfile and docs scanner stays. The code scanners go.
3. TypeScript source, compiled JavaScript published.
4. Claude Code cost comes from transcript tokens in sessions, and from the headless result in loops.
