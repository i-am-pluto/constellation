# workflows.chat

Chat with the agent: one turn from message to reply, the changes it proposes, and applying your decision on them.

**Edit this when you** change how chat answers, what it is told or what a proposal does.
**Start at** `runner.py`, then `prompt.py`, `turn_stream.py` and `decisions.py`.

## Exposes
- `dependencies.get_tool_services` — dependency: what the MCP tools use
- `pages.router` — HTML pages
- `proposals.ProposalService` — proposals in Postgres: create, list, decide once
- `routes.router` — JSON API routes

## Uses
- `workflows.questions`: `dependencies.get_question_service`, `models.Answer`, `service.QuestionService`
- `agent.run`: `dependencies.get_agent_store`, `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `workflows.sessions`: `background.spawn_session_task`, `dependencies.get_event_log`, `dependencies.get_session_jobs`, `jobs.JobStore`, `models.EventType`, `models.Job`, `routes.answer_session`, `routes.session_events`, `session_view.session_view`
- `workflows.tools`: `assembly.run_assembly`, `catalog.call_summary`, `catalog.short_tool_name`, `dependencies.get_base_url`, `dependencies.get_run_tokens`, `models.RunContext`, `models.ToolServices`, `run_tokens.RunTokens`, `server.run_access`
- `graph.links`: `service.add_link`
- `graph.model`: `dependencies.get_graph_service`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.user_source`, `privacy.GraphGrantStore`, `service.GraphService`
- `integrations.connectors`: `catalog.catalog_entry`
- `integrations.directories`: `service.add`
- `agent.harness`: `dependencies.get_harness_runtime`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `ports.HarnessRuntime`
- `integrations.vendors`: `client.call_tool`, `service.add`, `store.VendorStore`
- `shared`: `redaction.new_id`, `redaction.scrub`, `redaction.scrub_obj`

## Owns
- route `/api/chat*`, `GET /chat`
- table `proposals`
