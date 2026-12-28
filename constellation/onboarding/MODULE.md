# onboarding

Onboarding a repository in three layers: scanners, one agent run, questions.

## Exposes
- `chat_scan.start_scan_callback` — the `start_scan` chat tool's way into onboarding
- `routes.router` — JSON API routes

## Uses
- `agents`: `dependencies.get_agent_store`, `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `chat`: `dependencies.get_tool_services`
- `graph`: `dependencies.get_graph_service`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.user_source`, `privacy.GraphGrantStore`, `service.GraphService`
- `harness`: `dependencies.get_harness_runtime`, `models.RunRequest`, `ports.HarnessRuntime`
- `links`: `link_calls`
- `questions`: `dependencies.get_question_service`, `models.Question`, `service.QuestionService`
- `redaction`: `scrub`
- `safe_files`: `validate_repo_url`
- `scanners`: `importer.canonical_slug`, `importer.import_scan`, `incremental.IncrementalCache`, `models.RepoContext`, `registry.ScannerRegistry`, `registry.discover`, `store.PostgresScanStateStore`
- `sessions`: `background.spawn_session_task`, `dependencies.get_event_log`, `dependencies.get_session_jobs`, `http_errors.coded_error`, `jobs.JobStore`, `models.EventType`, `models.Job`, `models.JobStatus`, `models.Step`, `recorder.GraphRecorder`, `session_view.session_view`
- `tools`: `assembly.run_assembly`, `dependencies.get_base_url`, `dependencies.get_run_tokens`, `models.RunContext`, `models.ToolServices`, `run_tokens.RunTokens`, `server.run_access`

## Owns
- route `/api/onboard`, `/api/jobs/{job_id}`, `POST /api/sessions`, `POST /api/sessions/{id}/resume`
- env `CONSTELLATION_REPOS_ROOT`
- route `/api/onboard`, `/api/jobs/{job_id}`, `POST /api/sessions`, `POST /api/sessions/{id}/resume`
- env `CONSTELLATION_REPOS_ROOT`
- files `onboarding/SKILL.md`, repository checkouts in the work dir
- env `CONSTELLATION_WORKDIR`
