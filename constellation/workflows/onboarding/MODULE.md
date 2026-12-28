# workflows.onboarding

Onboards a repository in three layers: scanners, one agent run, questions.

**Edit this when you** change what is learnt about a new application.
**Start at** `orchestrator.py`, then the `*_layer.py` files and `SKILL.md`.

## Exposes
- `builtin.ensure_builtins` — register the agents that ship with Constellation
- `chat_scan.start_scan_callback` — the `start_scan` chat tool's way into onboarding
- `routes.router` — JSON API routes

## Uses
- `workflows.chat`: `dependencies.get_tool_services`
- `workflows.questions`: `dependencies.get_question_service`, `models.Question`, `service.QuestionService`
- `agent.run`: `dependencies.get_agent_store`, `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `workflows.sessions`: `background.spawn_session_task`, `dependencies.get_event_log`, `dependencies.get_session_jobs`, `http_errors.coded_error`, `jobs.JobStore`, `models.EventType`, `models.Job`, `models.JobStatus`, `models.Step`, `recorder.GraphRecorder`, `session_view.session_view`
- `workflows.tools`: `assembly.run_assembly`, `dependencies.get_base_url`, `dependencies.get_run_tokens`, `models.RunContext`, `models.ToolServices`, `run_tokens.RunTokens`, `server.run_access`
- `graph.links`: `service.link_calls`
- `graph.model`: `dependencies.get_graph_service`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.user_source`, `privacy.GraphGrantStore`, `service.GraphService`
- `graph.scanners`: `importer.canonical_slug`, `importer.import_scan`, `incremental.IncrementalCache`, `models.RepoContext`, `registry.ScannerRegistry`, `registry.discover`, `store.PostgresScanStateStore`
- `agent.harness`: `dependencies.get_harness_runtime`, `models.RunRequest`, `ports.HarnessRuntime`
- `shared`: `redaction.scrub`, `safe_files.validate_repo_url`

## Owns
- route `/api/onboard`, `/api/jobs/{job_id}`, `POST /api/sessions`, `POST /api/sessions/{id}/resume`
- env `CONSTELLATION_REPOS_ROOT`
- files `onboarding/SKILL.md`, repository checkouts in the work dir
- env `CONSTELLATION_WORKDIR`
