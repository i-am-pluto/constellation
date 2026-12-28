# Constellation

Which apps exist, who owns them and who calls whom, as tools inside Claude Code and omp. The answers come from a
context repo (markdown with YAML frontmatter), a local SQLite index and the code graph.

## Requirements

- Node 24 or later, as `node` on PATH.
- For the code graph only: codebase-memory-mcp **0.13.0**, with `CSTL_CBM_BIN` set to the binary (or
  `codebase-memory-mcp` on PATH). Do not run its `install` command.

## Install

Claude Code, from a checkout of this repository:

```sh
claude plugin marketplace add /path/to/constellation
claude plugin install constellation@constellation
# or, for one session only:
claude --plugin-dir /path/to/constellation/plugin
```

The tools are `mcp__plugin_constellation_cstl__list_apps`, `…get_app`, `…app_links` and `…search_context`. To
let a headless run use them: `--allowedTools mcp__plugin_constellation_cstl`.

omp (`--plugin-dir` does not load the extension):

```sh
omp plugin link /path/to/constellation/plugin
omp plugin uninstall constellation   # to remove it
```

The `cstl` command, and a context repo:

```sh
cd /path/to/constellation/plugin && npm link
cstl init ~/team-context
cstl check
```

`init` records the context repo for your user. `--context <dir>`, `CSTL_CONTEXT` or a `workspace.yml` above the
current directory override it. A new session inside the context repo or one of its code repos is told which
apps are known; anywhere else it is told nothing.

## Code graph

List each app's repository in `workspace.yml`, then index:

```yaml
repos:
  orders: { path: ~/code/orders }
  web-checkout: { path: ~/code/web-checkout }
```

```sh
cstl graph index
cstl links orders --direction in
```

The line cited for a link found in code is where the calling function starts, not the call itself. Calls between
apps that share one repo are not detected; write those links in the app files.

## File format

One app per file, `apps/<name>.md`; `name` must equal the file name. A link is written in the **source** app's
file: `to: payments` in `orders.md` means orders calls payments. `decisions/*.md` and `tasks/*.md` are searched
too.

```markdown
---
name: orders
aliases: [order-service]
repo: orders
description: Accepts and tracks customer orders
owners: [checkout-team]
docs:
  - title: Orders runbook
    url: https://example.com/orders-runbook
links:
  - to: payments
    via: HTTP POST /v1/charges
    evidence:
      - { repo: orders, path: app.py, line: 11 }
    skills:
      - { do: call, skill: charges-client, when: writing code that calls payments }
      - { do: debug, skill: trace-checkout, when: a charge fails or times out }
connections:
  - role: logs
    kind: http
    use: opensearch
    info: { index: "orders-*", correlate: trace_id }
    auth: env:OPENSEARCH_TOKEN
    read: ["GET /orders-*/_search"]
    skills:
      - { do: query, skill: opensearch-errors, when: searching orders errors }
facts:
  - fact: orders calls payments at POST /v1/charges
    by: agent
    confidence: 0.8
    evidence:
      - { repo: orders, path: app.py, line: 11, hash: 9c1e44ab }
---
# Orders

Keeps the order state machine.
```

- Only `name` is required in an app. A link needs `to`; a connection needs `role` and `use`.
- Defaults: `by: person` (or `scanner`, `agent`), `status: current` (or `stale`, `disputed`), link
  `type: calls`, empty lists.
- `auth` names an environment variable as `env:NAME`. Never put a secret in these files.
- `path` is the app's subdirectory when several apps share a repo.

## Develop

```sh
npm install
npm test            # also checks that dist/ matches the source
npm run typecheck
npm run build       # dist/ is committed: rebuild before committing
```
