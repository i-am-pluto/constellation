# api

The HTTP server: it wires every module together, serves the JSON API and renders the pages. Nothing imports it.

## Exposes
- none

## Uses
- `agents`: `builtin.ensure_builtins`, `models.AgentDef`, `runner.AgentDisabled`, `runner.AgentNotFound`, `runner.run_agent`, `store.AgentRun`, `store.AgentStore`, `store.agent_key`
- `board`: `models.BOARD_COLUMNS`, `models.TRANSITIONS`, `models.TaskStatus`, `service.BoardService`, `service.InvalidTransition`, `service.StatusConflict`, `service.TaskNotFound`
- `chat`: `proposals.ProposalClosed`, `proposals.ProposalNotFound`, `proposals.ProposalService`, `runner.ChatRunner`, `runner.TurnInProgress`, `runner.UNTITLED`, `runner.title_from`
- `config`: `allowed_hosts`, `get_settings`
- `connectors`: `catalog.CATALOG`, `catalog.catalog_entry`
- `directories`: `add`
- `graph`: `migrate.run_migrations`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `service.GraphService`, `service.GraphValidationError`, `store.PostgresGraphStore`
- `harness`: `base.HarnessRuntime`, `base.RunRequest`, `select.runtime_from_env`, `transcripts.list_transcript`
- `links`: `peers`
- `loops`: `runner.LoopRunner`, `scheduler.Scheduler`, `store.Loop`, `store.LoopStore`
- `onboarding`: `jobs.Job`, `jobs.JobStore`, `orchestrator.Onboarding`, `orchestrator.check_scan_target`, `orchestrator.seed_graph`
- `questions`: `models.Answer`, `models.Question`, `models.QuestionStatus`, `service.QuestionClosed`, `service.QuestionNotFound`, `service.QuestionService`
- `redaction`: `scrub`, `scrub_obj`
- `safe_files`: `validate_repo_url`
- `scanners`: `backstage.generate.generate_catalog_info`, `registry.ScannerRegistry`
- `sessions`: `models.JobStatus`, `models.TERMINAL_STATES`, `store.PostgresEventLog`
- `tools`: `run_tokens.RunTokens`, `server.ToolServices`, `server.mount_tools`
- `ui`: `words.ago`, `words.sure`
- `vendors`: `bundle.BundleError`, `client.call_tool`, `models.ToolAccess`, `models.Vendor`, `models.VendorKind`, `oauth.LoginStateUnknown`, `oauth.PENDING`, `oauth.client_metadata_document`, `oauth.finish`, `oauth.public_url`, `oauth.start`, `secrets.SecretKeyMissing`, `service.add`, `service.inspect_with_logins`, `service.refetch`, `service.remove_files`, `service.set_tool_access`, `store.VendorExists`, `store.VendorNotFound`, `store.VendorStore`, `tokens.StoredLogin`, `tokens.save`

## Owns
- route `GET /`, `GET /api/health`, `/static`
- route `/api/agents*`
- route `/api/agents/runs/{run_id}/transcript`, `/api/backstage/*`, `/api/chat*`, `/api/directories`, `/api/loops*`
- route `/api/nodes*`, `/api/edges*`, `/api/graph`, `/api/applications/{app_id}/neighborhood`, `/api/types`, `/api/search`, `/api/edge-types`
- route `/api/onboard`, `/api/jobs/{job_id}`, `/api/sessions*`, `/api/questions*`, `/api/tasks*`, `/api/vendors*`, `/oauth/callback`, `/oauth/client-metadata.json`
- route `GET /apps*`, `/fragments/*`, `/board*`, `/chat`, `/graph`, `/jobs*`, `/loops*`, `/vendors*`
- env `CONSTELLATION_AGENT_TOKEN`, `CONSTELLATION_INTERNAL_URL`, `CONSTELLATION_REPOS_ROOT`
