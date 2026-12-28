# Constellation as an omp plugin: design

Status: draft, awaiting approval. Replaces `OMP_HARNESS_PLAN.md` (Python driving omp, the opposite direction).

## 1. Intent

Run the software development lifecycle of several teams, each with its own documentation habits and application
demands, from the omp chat. omp supplies the harness, models, providers, MCP, plugins, skills, subagents and
approvals. Constellation adds the graph, onboarding, a board, workflows and loops, and a cost ledger, in
TypeScript.

Goals
- The omp chat is the primary interface. Data is shown as answers, terminal views, or files the user asks for.
- Automated SDLC through workflows: some shipped, some written and managed by the user, some run unattended.
- Board: a tracker now; later humans and agents work it together.
- Costing: model spend per app, task, workflow and team, with caps.

Non-goals (v1): web UI, webhooks, a hosted multi-user server, infrastructure or SaaS cost, cost estimation
before a run, agents picking tasks up on their own.

Anti-goals: a second agent stack; a second connector/login system beside omp's; an agent that pushes, merges,
deploys or writes to an outside tool without a grant.

## 2. Approaches

| | What | Trade-off |
| --- | --- | --- |
| **A. Plugin (chosen, pending approval)** | An omp plugin plus one small runner process from the same package | Keeps omp updates. Limited to the extension API |
| B. Fork omp | Constellation built into omp | Anything is possible; we own a fast-moving TS and Rust codebase and merge every release |
| C. Plugin over today's Python app | Python keeps graph and scanners | Rejected by the user: rewrite in TypeScript |

Why A. What Constellation needs against what an extension can do (omp 19.8.15):

| Need | omp mechanism |
| --- | --- |
| Graph, board, workflow tools for the model | `registerTool` |
| `/board`, `/costs`, onboarding dialogs | `registerCommand`, `ctx.ui`, tool renderers |
| Block or approve writes | `tool_call` hook, tool `approval` |
| Capture spend | `message_end` usage; extensions are rebound in subagents |
| Agents, skills, MCP servers | plugin `agents/`, `skills/`, `.mcp.json` |
| Database, scheduler | omp embeds Bun 1.5.0: `Bun.SQL`, `Bun.cron` (checked); `BUN_BE_BUN=1 omp x.ts` runs a script with no other runtime |
| Work while no omp session is open | **not available in an extension**: the runner (section 6) |

Fork only if a milestone 0 spike fails and no hook can be added upstream.

## 3. Parts

```
omp-constellation/            (this repository; the Python package goes at cutover)
  package.json                omp.extensions -> src/extension/index.ts
  src/core/                   graph, board, ledger, workflows, workspace; no omp imports
  src/scanners/               deterministic repo scanners
  src/extension/              tools, commands, hooks, renderers
  src/runner/                 scheduler and run executor
  agents/  skills/            node, category, subtype and onboarding skills
  workflows/                  shipped workflow files
  migrations/                 today's 001-023 SQL, unchanged, plus new ones
```

`core` is the only code with SQL. `extension` and `runner` call it.

## 4. Workspace (one per team)

A workspace is a directory, meant to be committed to git:

```
.constellation/
  workspace.yml   name, database URL env var, repo roots, people, where docs live, tool conventions, budgets
  workflows/      the team's own workflows; same id as a shipped one overrides it
  skills/         team conventions
```

- One Postgres database per workspace. No `workspace_id` column; teams cannot see each other's data. The first
  workspace uses today's database (compose, port 55443) until cutover, then moves by dump and restore to the
  shared `datastore` server (`datastore/apps.json`). New migrations only add, so the Python app keeps working
  until then.
- A session finds its workspace from cwd: the nearest `.constellation/`, else the registry
  `~/.omp/agent/constellation.yml` (workspace path and repo roots). No match: tools are hidden and only
  `/constellation init` is offered.
- Secrets stay in the environment or omp's auth store, never in workspace files.

## 5. Graph, onboarding, connectors, board

**Graph.** Same tables, types-as-data, merge policy (user over scanner over model, tombstones, `graph_events`),
trigram search and app-to-app links. Teams add node and edge types as rows. Tools: the current graph, scan and
question tools under their current names.

**Proposals stay.** As today, the model changes the graph or an outside tool only by proposal, stored in
`proposals` and decided in chat or `/inbox`. The exceptions are scanner facts and onboarding's model facts, which
`drift` and `onboard` may write at any autonomy level.

**Onboarding**, two levels:
1. Workspace (`/constellation init`): asks about team, repositories, documentation locations, tools in use and
   budgets; writes `workspace.yml`.
2. Application (shipped `onboard` workflow, also startable from chat): scanners, then an agent that records model
   facts with `how`, then questions for gaps and low confidence. Resumable per step. Answers become locked facts.

**Connectors.** omp MCP servers and plugins are the only connectors. A connector node names an omp MCP server (or
CLI/skill); the edge keeps `connection_info`. `load_connection(app, edge)` returns the node, category and subtype
skills plus that server name. Today's vendor store, OAuth, token encryption, inspection and local servers are
deleted. The Python local servers are not ported: each is replaced by an omp built-in (GitHub, GitLab, file
reading) or a third-party MCP server or CLI, added when a workspace needs it. At cutover each connector node's
`vendor_id` is mapped to a server name by asking; here that is one vendor (Notion, never logged in). A context
directory becomes a docs location in `workspace.yml`; existing `listed_in` edges stay.

**Write policy** (`tool_call` hook). Every MCP call is read or write, from a per-server read list in
`workspace.yml`; unlisted means write. When a server is added, the agent drafts the list (from `readOnlyHint` if
milestone 0 finds it visible) and the user approves it. Interactive: a write asks. Unattended: a write is blocked
unless the step grants that `server/tool`. Private categories (comms) need a workspace grant even to read.

**Board.** Tasks stay `task` graph nodes with today's states, transitions, dedupe and compare-and-set moves.
Add `assignee` (person or run id) so later collaboration needs no model change. v1: create, move, list, link to
app, `/board` view. Nothing starts from the board on its own.

## 6. Workflows, loops and the runner

A workflow is a YAML file:

```yaml
id: docs-freshness
scope: { apps: all }              # or names, or a graph filter such as owned_by
triggers: [ { cron: "0 6 * * 1" } ]   # also: manual, new_commits, task_status
autonomy: report                  # report | propose | worktree | pr
budget: { run_usd: 1.5, day_usd: 5 }
steps:
  - id: check
    agent: investigator           # any omp agent definition
    role: smol                    # omp model role
    prompt: Compare the docs for {{app}} with the code and list what is stale.
    output: { stale: array }      # JSON schema; a step without valid output fails
  - id: fix
    when: check.stale.length > 0  # field comparisons only, no code
    agent: implementer
    gate: human                   # none | human | { command: "npm test" }
    grants: []                    # MCP writes this step may make
```

- **Shipped:** `onboard`, `drift` (rescan and report), `implement-task` (plan, approve, implement, test, review),
  `review` (a branch or PR). **User's own:** hand-written, or asked for in chat (`propose_workflow` shows the
  YAML, approval writes the file). Loops are workflows with a cron trigger.
- **Autonomy** is the ceiling for a run. `report` reads only; `propose` leaves proposals; `worktree` edits in a
  fresh git worktree; `pr` may push that branch and open a PR. No level merges or deploys.
- **Local enablement.** Workflow files arrive by git, so no trigger, `worktree` or `pr` level, grant or command
  gate takes effect until the user enables that file's hash on this machine. Any change disables it again. This
  also decides which machine fires a cron when several share a database.
- **Agents in steps.** A headless child is a main session, so the runner turns the agent definition into system
  prompt, tool list and model flags.
- **State** in Postgres: `runs`, `run_steps`. queued, running, waiting (gate), succeeded, failed, capped,
  cancelled. A run records the workflow file's hash and content, so editing a file never changes a run in flight.
- **Runner:** `runner` as a systemd user service. Each tick: fire due triggers, claim queued work
  (`FOR UPDATE SKIP LOCKED`, lease with heartbeat; an expired lease is retried once), run one step as a headless
  `omp --mode rpc` child in the repository or worktree. The child loads this same plugin and reads its run id,
  grants and autonomy from the run row. Default concurrency 1 (this host has 3.5 GB). Missed cron firings run once.
- **Foreground:** `/run <workflow>` enqueues and follows the same path. If no runner is up, the session says so
  and offers to execute the run itself.
- **Gates** show in the chat (`/inbox`, plus a notice at session start); approving resumes the run. A gate shows
  the diff or output being approved.
- **Autonomy enforcement** is the `tool_call` hook in the child. A shell command cannot be reliably classified, so
  `report` and `propose` steps get no `bash`, `eval` or write tools at all. `worktree` and `pr` steps are not a
  sandbox: omp has full host access. Stated limit; container isolation is later work.

## 7. Costing

- `usage_ledger`: workspace-local rows of session, entry id (unique, so replays do not double count), time,
  provider, model, input, output, cache read and write, cost, app, task, run, step.
- Recorded from assistant `message_end` in every session with the plugin, including subagents and runner children,
  plus the session's `model_usage` entries (compaction, titles, web search) read at turn end.
- Attribution: run and step from the run row; app from cwd's repository node; task from `/task focus <id>`.
  Unattributed spend is kept and shown as such.
- Caps: a run or step over budget is aborted and marked `capped`; workflow day and workspace month budgets stop
  new runs from starting. Interactive sessions only warn.
- On a subscription login the figure is list-price equivalent, not a bill, and is labelled so.

## 8. Showing data

Query tools return structured rows; the chat formats them as asked. `/board`, `/costs`, `/inbox`, `/graph <app>`
are terminal views. `export` writes markdown, CSV, Mermaid or a self-contained HTML graph on request.

## 9. Milestones

Each ends usable and tested (`BUN_BE_BUN=1 omp test`).

0. **Spikes** (throwaway): linked plugin registers a tool and queries the database; `web-tree-sitter` loads from a
   plugin; a headless child gets a run id, runs as a given agent definition and blocks an ungranted write;
   subagent and side-call usage is captured; whether `tool_call` can see MCP `readOnlyHint`. Any other failure
   comes back to this design.
1. Core store and graph tools over the existing database, read and write.
2. Scanners and both onboarding levels. Parity test: on every repository in the current graph, the TypeScript
   scanners produce the same scanner nodes and edges as the Python ones; differences are listed and accepted.
3. Board and cost ledger.
4. Connectors and write policy.
5. Workflow engine, runner, shipped workflows, `propose_workflow`.
6. Cutover: move the database, stop and remove `constellation.service`, delete the Python package, update
   `DESIGN.md`, README and any hub or brand registration. Dropped on purpose: web UI and web chat (history stays
   in its tables), `dev/cs.py`, the Backstage export, the old loops (none exist here).

Python keeps running until milestone 6. Scanners and the engine are the two large pieces.

## 10. Risks

- omp updates itself on this host and the extension API moves. Import only from the package root; a smoke test
  that loads the plugin and calls one tool; pin omp on machines that run unattended loops.
- Unattended runs spend money and can use a subscription login in a way its provider's terms restrict. Loops need
  an API key or the user's explicit acceptance.
- Two sessions and the runner share one database: every state change is compare-and-set.
- A scanner rewrite can lose facts silently; hence the parity test.

## 11. Left to the builder

Table columns, tool parameter shapes, command layout, the `when` expression grammar, renderer looks.
