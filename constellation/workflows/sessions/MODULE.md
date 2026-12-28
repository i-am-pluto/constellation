# workflows.sessions

Jobs and chats: their rows, the append-only event log they stream to the browser, and their pages.

**Edit this when you** change job states, events or the live stream.
**Start at** `models.py`, then `store.py` and `event_stream.py`.

## Exposes
- `background.spawn_session_task` — run a job or chat turn in a task that outlives its request
- `dependencies.get_event_log` — dependency: the event log
- `dependencies.get_session_jobs` — dependency: the job store
- `http_errors.coded_error` — the {code, message} HTTP error of sessions and onboarding
- `jobs.JobStore` — jobs and chats in Postgres
- `models.EventType` — the event types of a job or chat
- `models.Job` — a job or chat and its steps
- `models.JobStatus` — job states
- `models.Step` — one onboarding layer of a job
- `pages.router` — HTML pages
- `recorder.GraphRecorder` — turns graph history into `graph_change` events
- `routes.answer_session` — answer the question a job or chat is waiting on
- `routes.router` — JSON API routes
- `routes.session_events` — the event stream of one job or chat
- `session_view.session_view` — a job as the API returns it
- `store.PostgresEventLog` — the event log of jobs and chats

## Uses
- `workflows.questions`: `dependencies.get_question_service`, `exceptions.QuestionClosed`, `exceptions.QuestionNotFound`, `models.Answer`, `models.Question`, `models.QuestionStatus`, `service.QuestionService`
- `graph.model`: `exceptions.GraphValidationError`, `store.PostgresGraphStore`
- `agent.run`: `transcripts.list_transcript`
- `shared`: `config.get_settings`, `redaction.scrub_obj`

## Owns
- table `jobs`
- route `GET /api/sessions*`, `POST /api/sessions/{id}/answer`, `GET /jobs*`, `/fragments/jobs/*`
- table `job_events`
