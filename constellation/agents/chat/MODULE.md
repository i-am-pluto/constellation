# agents.chat

Chat with the agent: turns, proposals and applying a decision.

## Exposes
- `dependencies.get_tool_services` — dependency: what the MCP tools use
- `pages.router` — HTML pages
- `proposals.ProposalService` — proposals in Postgres: create, list, decide once
- `routes.router` — JSON API routes

## Uses
- `agents.questions`: `dependencies.get_question_service`, `models.Answer`, `service.QuestionService`
- `agents.runs`: `dependencies.get_agent_store`, `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `agents.sessions`: `background.spawn_session_task`, `dependencies.get_event_log`, `dependencies.get_session_jobs`, `jobs.JobStore`, `models.EventType`, `models.Job`, `routes.answer_session`, `routes.session_events`, `session_view.session_view`
- `agents.tools`: `assembly.run_assembly`, `catalog.call_summary`, `catalog.short_tool_name`, `dependencies.get_base_url`, `dependencies.get_run_tokens`, `models.RunContext`, `models.ToolServices`, `run_tokens.RunTokens`, `server.run_access`
- `graph.links`: `service.add_link`
- `graph.model`: `dependencies.get_graph_service`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.user_source`, `privacy.GraphGrantStore`, `service.GraphService`
- `harness.connectors`: `catalog.catalog_entry`
- `harness.directories`: `service.add`
- `harness.runtime`: `dependencies.get_harness_runtime`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `ports.HarnessRuntime`
- `harness.vendors`: `client.call_tool`, `service.add`, `store.VendorStore`
- `shared`: `redaction.new_id`, `redaction.scrub`, `redaction.scrub_obj`

## Owns
- route `/api/chat*`, `GET /chat`
- table `proposals`
