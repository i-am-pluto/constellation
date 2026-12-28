# agents

Everything that runs the model: runs, tools, sessions, chat, onboarding, loops and questions.

Parts, each with its own `MODULE.md`: `chat/`, `loops/`, `onboarding/`, `questions/`, `runs/`, `sessions/`, `tools/`.

## Exposes
- `chat.pages.router` — HTML pages
- `chat.proposals.ProposalService` — proposals in Postgres: create, list, decide once
- `chat.routes.router` — JSON API routes
- `loops.lifespan.schedule_loops` — run the loop scheduler for as long as the app is up
- `loops.pages.router` — HTML pages
- `loops.routes.router` — JSON API routes
- `loops.store.LoopStore` — loops and reports in Postgres; `check_plan` and `apply_plan` for proposed plans
- `onboarding.chat_scan.start_scan_callback` — the `start_scan` chat tool's way into onboarding
- `onboarding.routes.router` — JSON API routes
- `questions.routes.router` — JSON API routes
- `questions.service.QuestionService` — generate, list, add and answer questions
- `runs.builtin.ensure_builtins` — register the agents that ship with Constellation
- `runs.routes.router` — JSON API routes
- `runs.store.AgentStore` — agent definitions and runs in Postgres; `fail_running` closes cut-off runs
- `sessions.jobs.JobStore` — jobs and chats in Postgres
- `sessions.pages.router` — HTML pages
- `sessions.routes.router` — JSON API routes
- `sessions.store.PostgresEventLog` — the event log of jobs and chats
- `tools.models.ToolServices` — the services tools work with
- `tools.run_tokens.RunTokens` — short-lived per-run tokens
- `tools.server.mount_tools` — serve the tools at /mcp
