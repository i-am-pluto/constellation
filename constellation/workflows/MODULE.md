# workflows

What Constellation uses the agent for (chat, onboarding, loops, questions), and the tools the agent gets to work on the graph.

**Edit this when you** change what the agent is asked to do or what happens with its answer.
**Start at** `chat/runner.py`; it shows a whole turn.

Parts, each with its own `MODULE.md`: `chat/`, `loops/`, `onboarding/`, `questions/`, `sessions/`, `tools/`.

## Exposes
- `chat.pages.router` — HTML pages
- `chat.proposals.ProposalService` — proposals in Postgres: create, list, decide once
- `chat.routes.router` — JSON API routes
- `loops.lifespan.schedule_loops` — run the loop scheduler for as long as the app is up
- `loops.pages.router` — HTML pages
- `loops.routes.router` — JSON API routes
- `loops.store.LoopStore` — loops and reports in Postgres; `check_plan` and `apply_plan` for proposed plans
- `onboarding.builtin.ensure_builtins` — register the agents that ship with Constellation
- `onboarding.chat_scan.start_scan_callback` — the `start_scan` chat tool's way into onboarding
- `onboarding.routes.router` — JSON API routes
- `questions.routes.router` — JSON API routes
- `questions.service.QuestionService` — generate, list, add and answer questions
- `sessions.jobs.JobStore` — jobs and chats in Postgres
- `sessions.pages.router` — HTML pages
- `sessions.routes.router` — JSON API routes
- `sessions.store.PostgresEventLog` — the event log of jobs and chats
- `tools.models.ToolServices` — the services tools work with
- `tools.run_tokens.RunTokens` — short-lived per-run tokens
- `tools.server.mount_tools` — serve the tools at /mcp
