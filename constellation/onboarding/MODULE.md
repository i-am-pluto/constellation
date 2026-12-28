# onboarding

Onboarding a repository in three layers: scanners, one agent run, questions. Also owns the job/chat rows.

## Exposes
- `jobs.Job` — a job or chat and its steps
- `jobs.JobStore` — jobs and chats in Postgres
- `orchestrator.Onboarding` — the three onboarding layers for one repository
- `orchestrator.check_scan_target` — refuse a scan that would re-point an application
- `orchestrator.seed_graph` — write the application and repository a person named

## Uses
- `agents`: `models.AgentDef`, `runner.run_agent`, `store.AgentStore`
- `graph`: `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.user_source`, `privacy.GraphGrantStore`, `service.GraphService`
- `harness`: `base.HarnessRuntime`, `base.RunRequest`
- `links`: `link_calls`
- `questions`: `models.Question`, `service.QuestionService`
- `redaction`: `scrub`
- `safe_files`: `validate_repo_url`
- `scanners`: `base.RepoContext`, `importer.canonical_slug`, `importer.import_scan`, `incremental.IncrementalCache`, `incremental.PostgresScanStateStore`, `registry.ScannerRegistry`, `registry.discover`
- `sessions`: `models.EventType`, `models.JobStatus`, `models.can_move`, `recorder.GraphRecorder`
- `tools`: `assembly.run_assembly`, `run_tokens.RunContext`, `run_tokens.RunTokens`, `server.ToolServices`, `server.run_access`

## Owns
- table `jobs`
- files `onboarding/SKILL.md`, repository checkouts in the work dir
- env `CONSTELLATION_WORKDIR`
