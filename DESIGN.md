# Constellation: design

Constellation is a **harness and a graph**. The graph holds your software estate as typed nodes and edges; the
harness runs a Claude agent that reads the graph, reaches your outside tools through the edges, and proposes
changes for a person to accept. This file is the overview of the code as it is; where they disagree, the code wins.
The planned replacement is in `docs/plugin/design.md`.

## 1. Principles

- Standalone: nothing about one company or machine is built in. Tools arrive as vendors; types are data.
- The agent never changes anything by itself. Reads run freely; every graph change and every vendor write is a
  proposal a person accepts, rejects or edits. Questions never block a run.
- Every fact says where it came from (`scanner:`, `model:`, `user:`) and how sure it is.
- One harness interface, two runtimes: `claude-code` (the host's `claude` CLI and its login; the default and what
  the tests and the acceptance run use) and `claude-sdk` (API credentials, for containers).
- The only things that run unasked are loops a person accepted, and they read and report. No build step for the UI.

## 2. The graph (`constellation/graph/model/`)

- **Node types** and **edge types** are rows (`node_types`, `edge_types`, `edge_type_pairs`), readable at
  `GET /api/types`. Built in: application, repository, deployment, connector, party, task, document, interface; 19 edge
  types, for example `depends_on`, `owned_by`, `documented_in`, `notifies_via`, `logs_in`, `stores_data_in`.
- An edge type that leads to an outside tool has a **category** (`documented_in` → docs, `notifies_via` → comms,
  `logs_in` → logs, `stores_data_in` → database, ...). That category picks the vendor and the skills for the edge.
- An edge to a connector carries **connection info**: a short markdown note an agent can digest quickly (which
  Notion workspace and page ids, which Slack channel, which index pattern). Edit it on the graph page.
- **Merge policy:** user beats scanner beats model; a user fact is locked at confidence 1; a rejected fact is
  tombstoned so a rescan does not bring it back; every change is appended to `graph_events`.
- Search uses trigram indexes (`/api/search`); the UI never loads the whole graph, only neighbourhoods.

- **Links between apps** (`constellation/graph/links/service.py`): `sends_to` and `receives_from` meet at an `interface` node
  (HTTP, queue, topic, event, table, library), with `path:line` evidence. Scans link calls whose URL names another
  app; the agent finds the rest and proposes them. A run about an app may read the code of the apps one hop away
  (never secret files) and use their read tools.

- **Directories** (`constellation/integrations/directories/`): a repository describing many applications, added as a vendor of
  category `directory` through the read-only context-repo connector. Every run can read it (or only apps with a
  `listed_in` edge); its `DIRECTORY.md`, or a guide saved on its node, says what is where.

**Board** (`constellation/board/`): tasks are graph nodes with guarded status moves (todo, approved, in progress,
MR raised, testing, merged, UAT, prod, or rejected with a reason).

## 3. Vendors (`constellation/integrations/vendors/`)

A vendor is a Claude **MCP server** or a Claude **plugin** (skills plus `.mcp.json`), onboarded and maintained on
the Connections page, from chat (catalog entries only), or at `/api/vendors`:

- **Add** from the catalog (`connectors/<category>/<subtype>/subtype.json`: bundled local servers such as markdown-docs, opensearch, gitlab, kubernetes, webhook,
  and docker-logs; official plugins pinned to a commit: Notion, Slack, Atlassian, Sentry, PagerDuty, Datadog), a plugin
  directory or git URL, or an MCP server URL. Bundles are validated (no path escapes, no oversized skills).
- **Inspect** lists each server's tools and classifies them read or write from MCP `readOnlyHint`; a person can
  override; re-inspection keeps the override and reports drift.
- **Log in** with OAuth (dynamic client registration, PKCE) or a static token. Tokens are stored only encrypted
  with `CONSTELLATION_SECRET_KEY` (Fernet) and never appear in logs, events or argv.
- **Test** calls one read tool.

## 4. The four-layer skill stack per edge

```
[node] -- skill -- connector category -- skill -- connector subtype -- skill -- actual connector
```

When a run concerns an application, `run_assembly` (`constellation/workflows/tools/assembly.py`) walks its edges to
connectors; `skill_stack` (`constellation/integrations/connectors/assembly.py`) gives the agent, per edge:

1. the **node skill** (`connectors/nodes/<type>`: what the node the edge starts at is);
2. the **category skill** (`connectors/<category>`: how to use any docs tool, any comms tool, ...). Category
   names are the folder names and the values of `edge_types.category`;
3. the **subtype skill** (`connectors/<category>/<subtype>`) and the vendor's own plugin skills (for example the
   Notion or Atlassian ones), loaded as a plugin dir;
4. the **actual connector**: the vendor, its status and tools, the account and the edge's connection info. A
   vendor set up for other categories is named as such, not blocked.

A connector naming a subtype but no vendor is asked about ("is it your vendor Y?") when exactly one added vendor
matches that subtype or an alias; it is never linked without that answer.

Only the read tools of those vendors are allowed; write tools can only be proposed (`propose_vendor_action`).
Vendors in private categories (comms) are left out until a person grants them (a `grant:<vendor>` question).

## 5. The harness (`constellation/agent/harness/`, `constellation/workflows/tools/`)

- `HarnessRuntime.run(RunRequest, on_event)` streams `RunEvent`s (text deltas, tool use, results) and returns a
  `RunResult` with the session id for resuming.
- Constellation's own tools (graph search and reads, `record_model_fact`, `create_question`, `propose_*`,
  `list_connections`, `load_connection`, `start_scan`, `show_in_graph`) are served over MCP at `/mcp`. Each run
  gets a short-lived bearer token that maps to its context (which chat or job, which application, whether it
  may record model facts), so both runtimes see the same tools and a tool call always lands in the right place.
- In claude-code mode each run is isolated from the person's own Claude Code setup: no user settings, hooks,
  memory or MCP servers, the built-in file and shell tools are off, and the MCP config is a 0600 temp file.

## 6. Onboarding (`constellation/workflows/onboarding/`)

A job in three layers, started from chat (`start_scan`) or `POST /api/sessions`:

1. **Scanners** (`constellation/graph/scanners/`): tree-sitter code facts, manifests, Dockerfile and compose (including
   external networks), CI, dependencies (with connector hints), docs (README, ADRs, runbooks, AGENTS.md and
   CLAUDE.md), CODEOWNERS, Backstage. Incremental by content hash.
2. **The agent** reads the checkout through read-only repo tools and records model facts with how it knows them.
3. **Questions**: gaps (no owner, no logs, ...) and low-confidence facts become questions; the agent's own
   questions (`create_question`) are kept. Answers become locked user facts.

Progress is an ordered event log streamed over SSE. A restart marks running jobs `interrupted`; they can resume.

## 7. Chat (`constellation/workflows/chat/`)

A chat is a job of kind `chat`, `idle` between turns. Each turn resumes the same harness session, streams the
reply (`message_delta`), shows tool calls, and leaves proposals as cards. Deciding a card applies it exactly
once (compare-and-set on `status='pending'`; a second decision gets 409 `proposal_closed`), and the next turn is
told what was decided. If the harness is not ready the chat says what to run (for example `claude auth login`).

### Loops (`constellation/workflows/loops/`)

A loop is a scheduled agent planned in chat (`propose_loop`; accepting the card creates it). A ticker in the
service runs due loops one at a time, one agent run per application, through the same path, caps and grants as a
chat turn. Runs have no write tool: they store a markdown report and may leave proposal cards in the planning
chat. A report's status comes from the tool calls made, so a run that read nothing says so. Missed runs happen once.

## 8. UI and API

- Chat first: a reading column, chats named by their first message, a graph pane only when there is something to show,
  Stop, and starter questions from the graph. People see names and words; ids and numbers stay in the APIs.
- Pages: Chat, Apps, Graph, Connections (`/vendors`) and Loops; Board and Jobs under More. Graph (one shared `GraphView`: fcose layout, expand on click, type chips,
  search, connection-info editor), htmx and plain JS; styles in
  `ui/web/static/css/app.css`.
- APIs: `/api/chat`, `/api/sessions`, `/api/graph`, `/api/nodes`, `/api/edges`, `/api/types`, `/api/search`,
  `/api/vendors`, `/api/directories`, `/api/backstage`, `/api/onboard`, `/api/jobs`, `/api/loops`, `/api/questions`, `/api/tasks`, `/api/agents`, `/mcp`, `/oauth/callback`, `/api/health`.

## 9. Running it

- On a host (claude-code mode): `dev/serve.sh --install` creates `.venv`, an env file outside the repository with
  a generated secret key, and a systemd user unit on `127.0.0.1:7811` with Postgres from compose on `55443`.
  Expose it with `tailscale serve`; set `CONSTELLATION_ALLOWED_HOSTS` so only that host name is answered.
- In a container (claude-sdk mode): `docker compose --profile container up -d --build` with API credentials;
  see `docs/model-access.md`.
- Tests: `dev/run-tests.sh` (unit, API, end-to-end with a scripted runtime, and Playwright browser tests).

## 10. Layout

The package is grouped by owner. A module has a `MODULE.md`: what it exposes, what it uses, and which tables,
routes, files and env vars it owns. A group (`agent`, `integrations`, `workflows`, `graph`, `ui`) has no code of its own; its `MODULE.md` lists all
that code outside the group may import. `constellation/MODULE.md` covers `__main__.py`.
`tests/test_modules.py` holds the code to that: only exposed symbols are imported, the Uses lists match the code,
only a table's owner has SQL for it, nothing private is reached across modules, neither modules nor groups
import in a cycle, and `agent` imports nothing but `shared`.

```
constellation/
  agent/        run an AI agent; knows nothing about graphs, chats or vendors
    harness/      adapters to what drives the model: ports (HarnessRuntime), claude_code, claude_sdk, select
    run/          agent definitions, capped runs, transcripts
  integrations/ outside tools an agent may use
    vendors/      bundle, inspect, store, oauth, tokens, secrets, client, local_server/
    connectors/   catalog, assembly; nodes/<type>/ and <category>/<subtype>/ skills, subtype.json and local bundles
    directories/  context directories
  workflows/    what we use the agent for
    tools/        catalog of Constellation tools, MCP server at /mcp, run tokens, run assembly, scripted harness
    sessions/     jobs, job states, event log, event stream
    chat/         runner, turn_stream, prompt, proposals, decisions
    onboarding/   orchestrator, seeding, one *_layer.py per layer, job_progress, start_session, chat_scan, SKILL.md
    loops/        schedule, store, runner, scheduler, lifespan
    questions/    service, generation, answering, store, completeness spec
  graph/        what we know
    model/        types as data, edge_type_registry, store (+ *_rows.py per table), service, queries, privacy, migrations/
    links/        links between applications
    scanners/     code, config, docs, manifests, backstage, adapters
  board/        tasks
  ui/
    web/          templates, static files, the words pages use
    apps/         application pages
  api/          app (factory), wiring (shared services), routers (the list of routers)
  shared/       config, redaction, safe_files
fixtures/       sample-app and family-app repositories used by tests
docs/           model access, CLI, style guide, the plugin design
```

A module's HTTP surface lives in the module, and a file's name says what is in it:

| file | holds |
| --- | --- |
| `routes.py` | JSON endpoints, as `router` |
| `pages.py` | HTML endpoints, as `router` |
| `dependencies.py` | `Depends` providers |
| `schemas.py` | HTTP request and response bodies |
| `models.py` | data classes, enums and pydantic domain models |
| `ports.py` | Protocols and ABCs |
| `exceptions.py` | exception classes |
| `service.py` | the module's operations |
| `store.py` | SQL |

Anything else gets a descriptive name; there is no `utils.py`, `helpers.py`, `common.py` or `base.py`, and
`__init__.py` re-exports nothing.

Methods: one job each; the name says what it does; reading a function body should read as steps at one level of
abstraction. Target at most ~25 lines; extract well-named private functions rather than comments.
