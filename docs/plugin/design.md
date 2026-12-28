# Constellation as a plugin for omp and Claude Code

Status: approved. Milestone 1 is built (`plugin/`). The old Python app is removed; it is at git tag `python-app`.

**One line:** Constellation keeps a team's system context (services, links, docs, logs, owners, decisions) up to
date by itself and runs the team's SDLC loops. The coding agent stays omp or Claude Code.

## 1. Plugin compared with today's app

✅ works · 🟡 partly · ❌ no

| Capability | Old Python app | Plugin |
| --- | --- | --- |
| Chat in your own terminal agent | ❌ its own web chat | ✅ omp or Claude Code |
| Models, logins, MCP, subagents, approvals | 🟡 built and maintained by us | ✅ the host's |
| Context injected into everyday coding | ❌ only inside Constellation | ✅ session hooks |
| Context updated from everyday work | ❌ scans, onboarding, its own chat | ✅ capture and distill |
| Code graph | 🟡 own scanners, 4.4k lines | ✅ dependency plus a small link layer |
| Cross-service links | 🟡 HTTP calls, model fills gaps | 🟡 same need for a model, see section 4 |
| Connectors | 🟡 own vendor store and OAuth | ✅ MCP, CLI, HTTP, files |
| Onboarding | ✅ three layers | ✅ same layers, in chat |
| Board | ✅ web page | 🟡 tracker in chat; no drag and drop |
| Cost | 🟡 per agent run only | ✅ per app, task, loop |
| Loops you own | 🟡 inside the web service | ✅ `cstl loop` runner you control |
| Agent orchestration | 🟡 own harness | ✅ host subagents in a session, runner across sessions |
| Web UI | ✅ | ❌ exported files instead |
| Shared live view for many users | ✅ one server | ❌ shared through git, not live |
| Webhooks, central audit | 🟡 possible to add | ❌ needs a server |

The gain is that work is not done twice: the harness, chat, model handling, logins and connectors are deleted.
The loss is a central, always-on, multi-user surface.

## 2. Shape

```mermaid
flowchart TB
  subgraph hosts["Where people work"]
    OMP["omp"]
    CC["Claude Code"]
  end
  subgraph plugin["Constellation plugin (one repository)"]
    A1["omp extension (thin)"]
    A2["hooks.json and .mcp.json (thin)"]
    SK["skills, agents, /setup"]
    CORE["core: TypeScript CLI cstl plus MCP server"]
    RUN["cstl loop: runner"]
  end
  subgraph data["Data"]
    GIT[("team context repo: markdown in git")]
    DB[("SQLite: index, runs, costs, queue")]
    CBM["codebase-memory-mcp: code graph"]
  end
  OMP --> A1 --> CORE
  CC --> A2 --> CORE
  SK --> OMP
  SK --> CC
  RUN --> CORE
  RUN -->|"claude -p"| CC
  RUN -->|"omp headless"| OMP
  CORE --> GIT
  CORE --> DB
  CORE --> CBM
  DB -.rebuilt from.-> GIT
```

- Everything with logic is in `core`. An adapter only maps host events to core calls, so a third host is small.
- Source is TypeScript; the published plugin is compiled JavaScript, because Node will not run TypeScript from
  `node_modules`. omp users install or link the plugin: `--plugin-dir` does not load its extension.
- Setup is one command: `/constellation:setup` (or `cstl setup`, described in `SETUP.md`). It checks Node,
  fetches the pinned graph binary, finds repositories and already-configured MCP servers, and installs the runner
  only if asked.

## 3. Store: SQLite, with git for what is shared

| Data | Lives in | Why |
| --- | --- | --- |
| Apps, links, connectors, docs pointers, decisions, tasks | markdown with frontmatter in a team context repo | reviewable, diffable, shared by pull |
| Search index of the above (FTS5 trigram) | SQLite | rebuildable at any time |
| Runs, run steps, cost ledger, capture queue, local enablement | SQLite | per machine, never shared |
| Code graph | codebase-memory-mcp's own SQLite | rebuildable |

SQLite in WAL mode handles several sessions and the runner on one machine. It is built into Node 24 and omp's Bun
(FTS5 trigram checked in both). No database server.

What this costs: two people cannot atomically claim the same task, and team cost totals need each machine to commit
a monthly summary (`cstl costs publish`). If either starts to hurt, a server store goes behind the same core
interface. Today's 51 nodes are exported to files once.

```
acme-context/
  workspace.yml            team, repos, tool conventions, budgets
  apps/orders.md           facts, owners, links, connections
  decisions/0007-idempotency-keys.md
  tasks/T-142.md
  workflows/incident-triage.yml
  skills/                  team conventions
```

A fact carries its origin and evidence:

```yaml
- fact: orders calls payments at POST /v1/charges
  by: agent            # person > scanner > agent
  evidence: [{ repo: orders, path: app.py, line: 11, hash: 9c1e... }]
  status: current      # current | stale | disputed
```

## 4. Graph: reuse, then add the missing layer

`codebase-memory-mcp` (MIT, one native binary, 165 grammars, SQLite, cross-repo links) replaces our scanners.
We call its CLI and do not run its `install`, which edits agent configs.

Tested with v0.13.0 on a four-service fixture:

| Link | Found |
| --- | --- |
| routes in each service | ✅ |
| `orders` to `inventory`, literal host URL | ✅ cross-repo edge |
| `orders` to `payments`, base URL from an env var | ❌ call and env var seen, not linked |
| `orders` to `notifications`, Kafka topic | ❌ both sides seen (emit, consume), not linked |

So it gives the facts and about one link in three on this sample. Our layer adds: env var to service resolution
from deploy manifests and `.env.example`; topic and queue matching across repos; spawned commands, vendored
libraries and shared databases; a small compose, Dockerfile and docs scanner; then an agent for the rest, which
must cite `path:line`. On eight real repositories here the tool found no cross-repo links, because their links are
of those last kinds (see `spike-results.md`). The fixture is small, not a benchmark, and no real HTTP or queue system has been tried.

Rejected: GitNexus (noncommercial licence), repowise (AGPL). Graphify (Apache-2.0) is the fallback, untested.
Risks: pre-1.0, a 336 MB binary; pinned version behind one module.

## 5. Worked example: a checkout platform

Five services, each with a different habit.

```mermaid
flowchart LR
  WEB["web-checkout<br/>Next.js"] -->|HTTP| ORD["orders<br/>Python"]
  ORD -->|"HTTP via PAYMENTS_URL"| PAY["payments<br/>Java"]
  ORD -->|gRPC| INV["inventory<br/>Go"]
  ORD -->|"Kafka order.created"| NOT["notifications<br/>Node"]
  PAY -->|"Kafka payment.failed"| NOT
  PAY -->|HTTPS| PSP["external card processor"]
```

| Service | Docs | Logs | Runtime | Alerts and tickets | Connector style |
| --- | --- | --- | --- | --- | --- |
| web-checkout | README | Vercel | Vercel | GitHub issues | CLI (`vercel`, `gh`) |
| orders | Confluence | OpenSearch | Kubernetes | Jira | remote MCP; HTTP API; CLI (`kubectl`) |
| payments | Notion | Datadog | ECS | PagerDuty | remote MCP with OAuth |
| inventory | markdown in repo | Loki | Argo CD | Slack channel | files; CLI (`logcli`, `argocd`) |
| notifications | Google Drive | CloudWatch | Lambda | Slack channel | MCP; CLI (`aws`) |

Which vendors have a usable MCP server is checked at onboarding, not assumed.

A connector is one record, whatever the style:

```yaml
# apps/orders.md
connections:
  - role: logs
    kind: http                 # mcp | cli | http | files
    use: opensearch
    info: { index: "orders-*", correlate: trace_id }
    auth: env:OPENSEARCH_TOKEN
    read: ["GET /orders-*/_search"]
  - role: runtime
    kind: cli
    use: kubectl
    info: { context: prod-eu, namespace: checkout }
    read: ["get", "describe", "logs"]
```

`cstl connector run` executes `cli` and `http` connectors from an argument list, never a shell string, and
refuses anything outside `read` unless a person approves. `mcp` calls are checked by the pre-tool hook against the
same list. Secrets are only ever referenced by name.

### Skills on edges

Every edge, service to service or service to tool, carries a list of skills, one for each kind of interaction. An
agent that crosses the edge gets the way of working for what it is doing, not one generic connector guide.

```yaml
# apps/orders.md
links:
  - to: payments
    via: "HTTP POST /v1/charges"
    skills:
      - { do: call,   skill: charges-client,        when: "writing code that calls payments" }
      - { do: change, skill: payments-contract,     when: "changing the request or response" }
      - { do: debug,  skill: trace-checkout,        when: "a charge fails or times out" }
      - { do: test,   skill: payments-sandbox,      when: "testing without the card processor" }
connections:
  - role: logs
    use: opensearch
    skills:
      - { do: query,   skill: opensearch-errors,    when: "searching orders errors" }
      - { do: triage,  skill: orders-log-triage,    when: "the hourly loop or an alert" }
```

```mermaid
flowchart LR
  ORD["orders"] -->|"call, change, debug, test"| PAY["payments"]
  ORD -->|"query, triage"| LOG["OpenSearch"]
  PAY -->|"consume, change, debug"| NOT["notifications"]
```

- Kinds are open text; `call`, `change`, `debug`, `test`, `query`, `triage`, `deploy` come with the plugin.
- A skill is an ordinary `SKILL.md`. It is reused across edges. The plugin ships defaults by edge type and tool,
  and a team skill of the same name replaces one. This replaces the old app's four connector skill layers.
- The session brief lists only names and `when`. `load_edge(from, to, do)` returns the text on demand.
- The distill step may draft or update a skill from work done, but a skill is instructions to an agent, so it is
  **never applied without a person**, unlike evidenced facts.
- A skill grants nothing: the `read` list and write approval still decide what runs.

## 6. Lifecycle

```mermaid
flowchart LR
  S["1 Setup"] --> O["2 Onboard"] --> W["3 Daily work"] --> C["4 Capture context"] --> W
  W --> D["5 Deliver a change"] --> P["6 Operate and loops"]
  P --> C
  P -->|"finding becomes task"| D
  O --> R["7 Retire an app"]
```

### Onboarding

```mermaid
sequenceDiagram
  actor U as You
  participant H as omp or Claude Code
  participant C as core
  participant G as code graph
  U->>H: /constellation:setup, then onboard orders
  H->>C: register repo
  C->>G: index, cross-repo link
  G-->>C: routes, calls, env vars, topics
  C->>C: resolve env vars and topics from manifests
  C-->>H: known facts and gaps
  H->>H: agent reads docs and config to fill gaps
  H->>U: where are orders logs? confirm payments link?
  U->>H: OpenSearch, orders-*
  H->>C: write apps/orders.md with evidence
  C-->>U: diff to review and commit
```

Onboarding is resumable: each step records what it finished. Answers are `by: person` and are never overwritten.

### Daily work and automatic context

```mermaid
sequenceDiagram
  participant H as host session
  participant C as core
  participant Q as queue (SQLite)
  participant F as context repo
  H->>C: session start in orders
  C-->>H: short brief: links, owners, logs, stale facts, open tasks
  H->>C: hooks record files touched, commands, connectors used, corrections
  H->>C: session end or before compaction
  C->>Q: redacted signals
  Q->>C: distill with a small model
  C->>C: checks: evidence exists, no secrets, no conflict
  alt new fact with code evidence
    C->>F: apply
  else changes or contradicts a fact
    C->>F: leave in inbox for a person
  end
```

- The brief is capped (about 1.5k tokens) and built without a model call.
- Staleness is deterministic: evidence hash differs, so the fact is `stale` and is not stated as true until
  re-checked.
- Only distilled facts reach git. Transcripts never do. People commit and merge as for any file.
- What people say in chat ("we moved payments logs to Datadog") is a proposal, applied on their confirmation.

### Delivering a change

Task: "add idempotency keys to payment capture".

```mermaid
flowchart TB
  T["task T-142"] --> I["impact from graph: orders, payments, notifications"]
  I --> PL["plan per repo, contract first"]
  PL --> G1{"person approves"}
  G1 --> B["worktree per repo: implement"]
  B --> TE["tests and contract check"]
  TE -->|fail| B
  TE --> RV["review agent"]
  RV --> G2{"person approves"}
  G2 --> PR["linked PRs with merge order"]
  PR --> M["people merge; existing CI deploys"]
  M --> OB["watch logs and alerts per connector"]
  OB -->|regression| T2["new task"]
  OB --> DONE["done: record decision"]
```

The plugin never merges or deploys.

### Operating: loops

A loop is a workflow file with a trigger. Shipped ones, which you may copy and override:

| Loop | Trigger | Does | Autonomy |
| --- | --- | --- | --- |
| drift | new commits | re-index, mark stale, re-verify | report |
| docs-freshness | weekly | compare Confluence, Notion and repo docs with code | propose |
| log-triage | hourly | new error patterns per service become tasks | propose |
| incident-context | on demand | alert, then recent changes, logs across callers, owner | report |
| dependency-bump | weekly | update, test, open PR | pr |

```yaml
id: log-triage
scope: { apps: [orders, payments] }
triggers: [{ cron: "0 * * * *" }]
host: claude            # claude | omp
autonomy: propose       # report | propose | worktree | pr
budget: { run_usd: 0.50, day_usd: 4 }
steps:
  - id: scan
    agent: investigator
    model: small
    prompt: Find error patterns in {{app}} logs since {{last_run}} that have no task.
    output: { findings: array }
```

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  running --> waiting: gate
  waiting --> running: approved
  waiting --> cancelled: rejected
  running --> succeeded
  running --> failed
  running --> capped: over budget
  failed --> queued: retry once
```

## 7. Orchestration, cost, safety

- **Two levels.** Inside a session the host's subagents do the parallel work, guided by our skills. Across time,
  and across the two hosts, `cstl loop` owns it: triggers, queue, leases, gates, retries, budgets. You start,
  stop, pause and inspect it (`cstl loop list|run|pause|logs|approve`). It is a systemd user service.
- **Enablement.** A workflow that arrives by git does not run unattended until you enable that exact version on
  your machine.
- **Unattended limits.** `report` and `propose` steps get no shell or edit tools, only `connector run`.
  `worktree` and `pr` steps are **not sandboxed**: they have your access.
- **Cost.** Ledger from host usage records (omp reports cost per message; Claude Code sessions need transcript
  tokens priced by us), per app, task and loop. Run and day caps stop loops; interactive
  sessions only warn. On a subscription the figure is list-price equivalent. Unattended use of a subscription
  login may breach provider terms: use API keys for loops.
- **Privacy.** Capture is opt-in per workspace, redacted before storage, and has an off switch per session.

## 8. Plan

Each milestone ends in something you use. The old Python app was removed after milestone 1, ahead of the plan; until a milestone lands, its feature is missing.

| # | Build | Done when |
| --- | --- | --- |
| 0 | Spikes: plugin loads in both hosts; Node runs the TypeScript from the install path (else bundle); hook payloads give usage and transcript; graph tool on your real repos compared with today's scanners; headless run with an agent and a budget in each host | written results; any "no" changes the design |
| 1 | core, file format, SQLite index, graph wrapper, both adapters, export of today's graph | both hosts answer "what calls orders?" |
| 2 | setup and onboarding, link resolvers, default edge skills | the five-service fixture onboards with all six links, each with its skills |
| 3 | brief, capture, distill, staleness, inbox | change a route, and the fact turns stale then updates |
| 4 | connectors: mcp, cli, http, files | one real question crosses two log systems |
| 5 | tasks, `/board`, cost ledger | a task shows its links and spend |
| 6 | runner, workflow files, shipped loops | drift and log-triage run unattended within budget; a killed run resumes |
| 7 | cutover: check nothing from the old app is missed (the app itself is already removed) | feature check against tag `python-app` |

Tests: the fixture above is the integration test for 1 to 4; adapters get one smoke test per host; the runner is
tested with a fake host command so no model is spent.

## 9. Decisions

1. One context repo per team, because links cross repositories.
2. New evidenced facts apply automatically; changed facts and all skills wait for a person.
3. The board is shared through git; live claiming waits until it is needed.
