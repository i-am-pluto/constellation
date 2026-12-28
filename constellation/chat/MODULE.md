# chat

Chat with the agent: turns, proposals and applying a decision.

## Exposes
- `proposals.ProposalClosed` — error: the proposal was already decided
- `proposals.ProposalNotFound` — error: no such proposal
- `proposals.ProposalService` — proposals in Postgres: create, list, decide once
- `runner.ChatRunner` — runs chat turns and applies decisions
- `runner.TurnInProgress` — error: the chat is already answering
- `runner.UNTITLED` — the title of a chat without a message
- `runner.title_from` — a chat title from its first message

## Uses
- `agents`: `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `connectors`: `catalog.catalog_entry`
- `directories`: `add`
- `graph`: `models.user_source`, `privacy.GraphGrantStore`
- `harness`: `base.HarnessRuntime`, `base.RunEvent`, `base.RunRequest`, `base.RunResult`
- `links`: `add_link`
- `questions`: `models.Answer`
- `redaction`: `new_id`, `scrub`, `scrub_obj`
- `sessions`: `models.EventType`
- `tools`: `assembly.run_assembly`, `catalog.call_summary`, `catalog.short_tool_name`, `run_tokens.RunContext`, `run_tokens.RunTokens`, `server.ToolServices`, `server.run_access`
- `vendors`: `client.call_tool`, `service.add`

## Owns
- table `proposals`
