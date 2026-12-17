# Constellation: design

Constellation is an SDLC automation platform built around a **knowledge graph** of your software estate.
Phase one covers the graph and harness-based onboarding. It replaces the old prototype Chotu.
The wire-level contracts are in `tasks/CONTRACTS.md`, and the task prompts and waves are in `tasks/`.
This file is the overview. Where the two disagree, `CONTRACTS.md` and the code win.

## 1. Goals and constraints

- Pure Python backend. One Dockerfile, one container (plus Postgres). No schedulers or cron: everything runs on demand.
- No vendor hardcoded in core. Vendors (GitLab, Slack, OpenSearch, ...) are plugins.
- UI: Cytoscape.js for the graph, htmx for interaction, a hand-written stylesheet (`static/css/app.css`, no Tailwind). There is no build step; all assets are vendored under `constellation/ui/static`.
- A person can find and fix a gap in under a minute.
- Skills guide the agent and never restrict it. Where variance is possible, we ship a skill plus a helper script, not a hardcoded call.

## 2. Graph model (`constellation/graph/`)

**Nodes (typed):** Application, Repository, Deployment, Connector, Party (person or team), Task, Document.
**Edges:** 15 typed relations (`depends_on`, `deployed_as`, `contains`, `logs_in`, `alerts_to`, `owned_by`, `tracked_in`, `costs_in`, `hosted_in`, `documented_in`, `routes_to`, `notifies_via`, `observed_in`, `called_by`, `concerns`). The allowed source and target types live in DB tables (`edge_types`, `edge_type_pairs`) and are readable at `GET /api/edge-types`.

Every node and edge carries `confidence`, a structured `source` (`scanner:<name>`, `model:<id>:<path>`, `user:<id>`), `last_verified_at`, `locked` and `tombstoned`.

**Merge policy:**
1. User answers win: confidence 1.0, locked.
2. Rank is user, then deterministic scanner, then model. A lower rank never overwrites a higher one.
3. A rejected fact is tombstoned, so rescans don't bring it back.
4. Every change is appended to `graph_events`.
5. Fuzzy facts (such as an app's purpose) go on a Document node, not on a locked Application node.
6. Code-level facts (symbols, calls) go in a `code_facts` side table. Only cross-service relations become edges.

Application ids are slugs (`application:payments-api`) reconciled through aliases, so rescans are idempotent.

Storage is Postgres through psycopg 3. A small Python runner applies numbered `migrations/NNN_*.sql` files (001 to 006: graph, scan state, questions, jobs, agents, task edges).
`GraphService` holds the policy and `GraphRepository` does the raw persistence.

## 3. Connectors (`constellation/connectors/`)

Two levels: **category** (an interface plus a `SKILL.md`) and **subtype plugin** (an implementation plus its own `SKILL.md`).

| Category | Plugins |
|---|---|
| source_control | gitlab (via glab) |
| logs_search | opensearch |
| alerting | radar (poll, because it has an HTTP API and no webhook) |
| communication | slack, webhook |
| task_tracking | jira |
| knowledge_docs | markdown |
| cost_observability | superset |
| kubernetes_observability | kubectl |

- `discover()` returns a Registry that finds plugins by directory. **A new subtype needs no core edit.**
- A Connector node says only *what* it is. Application-specific scope (index pattern, channel, namespace) lives on the **Application to Connector edge**.
- The skill chain is: app skill (optional), then category skill, then subtype skill, then edge params.
- Output is scrubbed (`scrub.py`) before it reaches the graph or a model.

## 4. Onboarding in three layers

1. **Deterministic scanners** (`constellation/scanners/`): tree-sitter code facts, manifests, Dockerfile and config, docs, Backstage `catalog-info.yaml`, and an adapter for external code-graph tools. They are incremental (content hashes in `scan_state`). Every result is written with `source=scanner:<name>`.
2. **Model inference** (`constellation/harness/`): an agent with graph tools fills what the scanners can't see. It uses the `HarnessRuntime` interface (`ClaudeSDKRuntime`, `StubRuntime`) and follows `harness/onboarding/SKILL.md`. Writes are tagged `model:<id>:<path>`.
3. **User questions** (`constellation/questions/`): remaining gaps become questions, based on `completeness.json` (for example: no logs connector, no owner). Answers are written as locked user facts.

**Privacy:** private sources (Slack, chat, session history) are opt-in per source through `PrivacyGate` grant stores.

A session is an onboarding job plus a persisted, ordered event log (`job_events`). Start it with `POST /api/sessions` (`POST /api/onboard` and `GET /api/jobs/{id}` are aliases); watch it on `GET /api/sessions/{id}/events` (SSE, replay with `Last-Event-ID`). Job states: `queued`, `running`, `waiting_for_user`, `completed`, `partial`, `failed`, `interrupted`. Layers 1 and 3 run without a model. With no model credentials layer 2 is `skipped` (`error_code=no_model_credentials`) and the job ends `partial`; if layer 2 fails, results of the other layers are kept. In layer 2 the agent can call `ask_user` (confirm a fact, free text, or a privacy grant): the question row and event are stored, the job is `waiting_for_user`, and the answer (`POST /api/sessions/{id}/answer`) becomes a locked user fact. A restart marks running or waiting jobs `interrupted`; the open question survives, can still be answered, and `POST /api/sessions/{id}/resume` re-runs layers 2 and 3 with the earlier dialogue in context. Model access: `docs/model-access.md`.

## 5. Other subsystems

- **Questions:** list, answer (accept, reject, edit), and regenerate. Answering an "add this edge" question creates a locked edge.
- **Board** (`constellation/board/`): tasks with statuses (todo, approved, rejected, and so on), compare-and-swap moves, and a required reason for rejection. Only people approve.
- **Agent manager** (`constellation/agents/`): `AgentDef` records, a capped runner, run records, and **manual trigger only** (no cron).
- **Backstage:** a scanner reads `catalog-info.yaml`; a generator drafts and optionally writes one back (`/api/backstage/draft` and `/write`).
- **Importer:** loads an existing graph export.

## 6. API and UI

- **Graph API:** `/api/nodes`, `/api/edges` (CRUD), `/api/graph`, `/api/applications/{id}/neighborhood`, `/api/edge-types`, `/api/connectors/{categories,plugins}`.
- **Other APIs:** `/api/sessions` (+ `/{id}`, `/events`, `/answer`, `/resume`), `/api/questions`, `/api/tasks`, `/api/agents` (+ `/runs/{id}/transcript`), `/api/onboard`, `/api/jobs/{id}`, `/api/backstage/*`, `/api/health`. `/api/connectors/plugins` carries `verified` and `verified_on` per plugin.
- **Pages (htmx and Jinja):** `/onboard` (the workspace: start form, live event stream, inline questions, graph pane; `/` redirects here), `/apps` (list and detail), `/graph` (canvas, edit panel, gap-fix flow), `/questions` (secondary view), `/board`, `/jobs` (list, timeline, transcript), `/connectors` (verified and unverified labels).
- **Styling:** `static/css/app.css` per `docs/style-guide.md`; no inline styles, no build step. Screenshot review: `docs/ui-review/REVIEW.md`.

## 7. Deployment

- `Dockerfile`: `python:3.12-slim`, non-root user (default uid 10001; compose runs it as `CONSTELLATION_UID:CONSTELLATION_GID` so the 0600 credentials mount is readable), curl plus the Kerberos client (`krb5-user`, `klist`, `/etc/krb5.conf`) for the radar plugin, no Playwright or Chromium, healthcheck on `/api/health`, entry `python -m constellation`. The pip index and CA bundle are build args and a BuildKit secret (the internal mirror and proxy CA), configured in `.env`.
- `docker-compose.yml`: `db` (postgres:16, volume `dbdata`) and `app` (image `constellation:local`), both `restart: unless-stopped`. The app listens on `127.0.0.1:8100`. `/home/dabasp/code` is mounted read-only at `/repos`.
- Mounts: repos read-only at `/repos`; the Claude credentials file read-only at `/run/claude/.credentials.json` (`CONSTELLATION_MCP_CREDENTIALS`); `DEVEX_AI_GATEWAY_TOKEN` is passed from the host env. The Kerberos ticket mount is a commented example.
- Run: `docker compose up -d --build`. Tests: `dev/run-tests.sh` (all suites against one test Postgres).

## 8. Layout

```
constellation/
  graph/        models, ports, store, service, queries, migrate, migrations/
  connectors/   base, registry, skillchain, scrub, tools, categories/, plugins/
  scanners/     registry, walker, incremental, importer, treesitter, manifests, configs, docs, backstage, adapters
  harness/      base, runtime, tools, privacy, stub, onboarding/
  agents/       store, runner, builtin
  questions/    service, completeness.json
  board/        models, service
  api/          app.py, routers/
  ui/           templates/, static/
fixtures/sample-app/   sample monorepo used for tests and live checks
tests/                 per-module tests plus tests/e2e (done-means checks)
tasks/                 task prompts T00..T80, INDEX.md, CONTRACTS.md
```

## 9. Status and known gaps

Evidence is in `docs/done-check.md`.

**Verified:**
- Full suite via `dev/run-tests.sh` (includes the Playwright UI tests): see `docs/done-check.md` for the last run.
- Session flow with a scripted runtime (start, SSE, inline question, answer lands as locked fact and as `graph_change`, rescan keeps it, restart then answer then resume) in `tests/e2e/test_session_flow.py`.
- No credentials: job ends `partial`, layer 2 `skipped`, message names the env variables (test and real container).
- Real model through the gateway: one layer-2 run of the sample app in the container completed, asked one question, wrote a fact; container restart mid-wait gave `interrupted` with the question open.
- Image: no Playwright, runs as a non-10001 uid, Claude CLI bundled in the wheel is x86_64 glibc and runs, curl has GSS-API/SPNEGO, `klist` present.
- Screenshots of every page, empty and seeded, reviewed (`docs/ui-review/REVIEW.md`); connectors page labels unverified plugins.

**Not verified or not done:**
- Timing of the gap fix (under one minute) needs a human: `docs/human-timing.md`.
- Radar and Jira inside the container need the human's Kerberos ticket and Claude login mounts; their labels say verified from host runs only. Slack, OpenSearch, GitLab, kubectl remain unverified.
- `claude_login` mode inside the container is unproven; the gateway is the working path.
- Answering a `confirm_fact` question that proposes a node without `name` through the answer route returns 422 `bad_answer` (the real model proposed such a node); the question then stays open.
- The `superset` plugin does not load in the image (`httpx` is a dev-only dependency).
- Known small items: `dev_ui` pytest marker not registered (warning), seed lacks `_kind` on session questions, a seeded waiting job shows `interrupted` after the startup sweep (see REVIEW D-52, D-72, D-73).
- The old Chotu host processes may still be running.
