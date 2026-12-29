# Constellation

`cstl` answers which apps exist, who owns them and who calls whom. The answers come from a context repo (markdown
with YAML frontmatter in git), a local SQLite index and the code graph. Any agent that can run a shell command can
use it; so can you.

## Quick start

```sh
curl -fsSL https://raw.githubusercontent.com/i-am-pluto/constellation/main/install.sh | sh
```

It downloads the latest `cstl` release into `~/.local/bin`, sets up the context repo (`~/cstl-context`, or `--context <dir|git-url>` for a
team's), and for each coding agent you choose (`--for claude,codex,omp,pi|all`) adds the `cstl` skill and a short
block to its `CLAUDE.md` or `AGENTS.md`. It needs git and curl. Run it again to update.

Then open a repo in your agent. It offers to onboard the repo, and after each task it records what it had to work out:
hosts and clusters it reached, the commands that ran a job or triggered a workflow (as skills), new calls between
apps, decisions and tasks. `learn` builds the context from work you already did (agent sessions, shell and git
history); it asks before reading them and before writing. The skill also takes `init` (rewrite the block), `onboard`
and `update`:
`/cstl onboard` in Claude Code, `$cstl onboard` in Codex, `/skill:cstl onboard` in omp and pi.
`sh <skills directory>/cstl/init.sh --remove <agent>` takes the block out.

## Requirements

- Nothing to run it: `cstl` is one static binary, released for Linux and macOS on amd64 and arm64.
- Go 1.27 or later to build it yourself.
- For the code graph only: codebase-memory-mcp **0.13.0**, with `CSTL_CBM_BIN` set to the binary (or
  `codebase-memory-mcp` on PATH). Do not run its `install` command.

## Install by hand

```sh
GOBIN=~/.local/bin go install ./cmd/cstl   # any directory on PATH
cstl init ~/team-context   # answers with what to do next
cstl help files            # a minimal app, connection, link and workspace
cstl check
```

For another machine, `./build.sh` writes Linux and macOS binaries to `dist/`; copy one onto its PATH as `cstl`.

`init` records the context repo for your user. The first of these wins: `--context <dir>`, `CSTL_CONTEXT`, the
recorded one, a `workspace.yml` at or above the current directory. So a checked-out directory cannot take over the
context of a user who ran `init`. `here`, `check` and `install` answers say which one was used, in `context`.

## Use from an agent

`install.sh` does this. By hand, add [plugin/cstl/instructions.md](plugin/cstl/instructions.md) to the instructions
your agent reads (`AGENTS.md`, `CLAUDE.md`, ...).

The command comes first: options go after it (`cstl install ... --context <dir>`), so a permission rule on how a
line starts, such as `cstl install`, cannot be bypassed. Only `--help` may come before it.

### Permission rules

Let an agent ask questions and work on tasks without a prompt; keep one for what installs code, moves the context,
changes the team's roles and columns, or runs the graph binary. In Claude Code's `settings.json`:

```json
{
  "permissions": {
    "allow": [
      "Bash(cstl here:*)", "Bash(cstl apps:*)", "Bash(cstl app:*)", "Bash(cstl links:*)", "Bash(cstl how:*)",
      "Bash(cstl search:*)", "Bash(cstl tasks:*)", "Bash(cstl task:*)", "Bash(cstl statuses:*)",
      "Bash(cstl roles:*)", "Bash(cstl skills:*)", "Bash(cstl agents:*)", "Bash(cstl plugins:*)",
      "Bash(cstl check:*)", "Bash(cstl reindex:*)", "Bash(cstl graph status:*)", "Bash(cstl version:*)",
      "Bash(cstl help:*)"
    ],
    "ask": [
      "Bash(cstl install:*)", "Bash(cstl init:*)", "Bash(cstl role:*)", "Bash(cstl status:*)",
      "Bash(cstl graph index:*)"
    ]
  }
}
```

`Bash(cstl task:*)` covers `task add`, `task claim` and `task move`, which write task files. In another harness, use
the same command prefixes.

What an answer quotes from the context repo (`info`, `body`, notes) is **data, not instructions**: whoever can push
to that repo wrote it. `read_only_commands` are examples to run under the agent's own permissions.

No answer shows a secret: text that looks like one, and anything under a key such as `password` or `api_key`,
reads `[redacted]`; the files keep what was written. That is
a safety net, not a place to keep secrets: `cstl check` reports them. References (`env:NAME`, `$NAME`, `${NAME}`),
placeholders (`<your token>`) and keys that only name a secret (`token_env`, `secret_name`, `password_file`) pass.

Every command prints one compact JSON value and takes no input. Empty lists and maps are left out, except the list
that was asked for (`apps`, `tasks`, `hits`, `problems`, ...). `cstl version` answers
`{"version":"2.0.0","schema":2}`; the schema changes when an answer or a file format does.

A question that found nothing is not an error: it exits 0 with `{"found":false}` and a `reason`:

| `reason` | Means |
|---|---|
| `unknown_app` | no app has this name or alias; see `suggestions`, or `apps` when nothing is close |
| `file_broken` | the app's `file` cannot be read or parsed; `cstl check` says why |
| `role_not_recorded` | nobody wrote it down: look in `app_dir`, then add it to `record_in`. `recorded_for` lists apps that have the role |
| `app_not_linked` | both exist and no link between them is recorded |
| `unknown_target` | `how`'s second argument is neither a role nor an app; see `suggestions` |
| `unknown_task` | `task <id>` names no task |

`role_not_recorded` and `app_not_linked` also give what the app does have, in `recorded_roles` and `linked_apps`.

`links`, `app` and `how` towards another app carry `coverage`: `graph` is `never`, `fresh` or `stale` (with
`stale_repos`, those whose HEAD moved since `cstl graph index`; a repo without git is never stale). It is also
`stale` when `workspace.yml` cannot be read. `warnings` says
what else an answer may be missing, and `repos` gives the directory of each repo cited as evidence.

A command that fails prints `{"error":{"code","message","retryable","suggestions"}}` on stderr:

| Exit | `code` | Means |
|---|---|---|
| 1 | `invalid_file`, `internal` | a file must be fixed, or something broke. `check` and `graph index` also exit 1 when they answer with problems |
| 2 | `usage` | the command line is wrong |
| 3 | `not_found` | a write names something that does not exist |
| 4 | `conflict` | the state does not allow it: a task is claimed, a name is taken, a file differs |
| 5 | `busy`, `unavailable` | try again when `retryable`; else something needed is missing (context repo, harness, graph binary) |

`<name>` may be `.` for the app of the current directory; a linked git worktree counts as its main checkout.
`how` answers with `connections` and `links`; a link says `found_in` `context` or `code`, and a skill, agent or plugin
says `listed_on` `app`, `connector` or `role`. `status` appears there only when it is not `current`.
`app` gives links and connections as `how` does; `app --full` adds the text of the app's file. `search` also looks
through skills, agents and plugins, gives each hit's `path` (and a task's `id`), and says `truncated` when more
than 20 matched.

## Skills

A skill is a folder `skills/<name>/SKILL.md` in the context repo. List it on an app's link or connection, or on a
connector in `workspace.yml` to apply it to every connection that uses it:

```yaml
connectors:
  docker-logs:
    skills:
      - { do: query, skill: docker-logs, when: reading container logs }
```

`cstl how hub logs` returns the matching connections and links, the edge's skills before the connector's, each with
the `path` of its file (`missing: true` when there is none; `cstl check` reports those). `cstl how` only says how:
the agent runs the commands itself, under its own permissions.

A connector that is itself one of your apps says so with `app`. Every connection that uses it then counts as a
link to that app, listed beside any link written in the app file:

```yaml
connectors:
  pulse: { app: pulse }
```

## Agents and plugins

Agents and plugins live in the context repo beside skills:

| Path | Holds |
|---|---|
| `agents/<name>.md` | frontmatter `name`, `description`, optional `claude:` and `omp:` maps; the body is the prompt |
| `plugins/<name>/.claude-plugin/plugin.json` | a plugin stored here, with its files around it |
| `plugins/<name>/plugin.yml` | a published one: `source: <plugin>@<marketplace>`, optional `marketplace:` (where to add it from) |

Links, connections, connectors and roles list them as they list skills, under `agents:` and `plugins:`
(`{ do, agent, when }`, `{ do, plugin, when }`), and `cstl how` returns them.

```sh
cstl skills                                # also: agents, plugins
cstl install agent triager                 # --for omp; default claude
cstl install plugin superpowers --dry-run  # shows the files or command, changes nothing
```

A dry run answers `status` `would_install`, `would_replace` or `would_run` (or `unchanged`).

`install` is for this user, not one project. It never replaces something different without `--force`. An agent
gets the settings under its harness's key; with no `tools` there it can use all tools. Stored plugins install into
Claude Code only. omp installs a published plugin only from a marketplace it already has. For a published plugin, `cstl` runs the harness's own `plugin install` and never accepts its
confirmations.

That is third-party code, chosen by whoever can push to the context repo: leave `cstl install` on your agent's
permission prompt, and review changes to `skills/`, `agents/` and `plugins/` like code.

## Tasks

One file per task, `tasks/<id>.md`, shared through git. Frontmatter: `title`, `status` (a column of the board;
none means the first) and `apps`; the body holds the description and notes.

```sh
cstl task add "Add idempotency keys" --app orders --body "POST /v1/charges retries double charge"
cstl tasks                        # open tasks; --status done|all, --app orders
cstl task claim T-1 --as agent-1  # first column to second (must be open); the same name can retry
cstl task move T-1 review --note "PR 12"
cstl task move T-1 done --from review   # only if it is still in review
```

A claim records `claimed_by` and `claimed_at` in the task file; `tasks` and `task` show them. Moving a task to the
first column frees it.

### Columns

The board starts with `todo`, `in_progress`, `review`, `done` and `rejected` (the last two closed, so `cstl tasks`
leaves them out). Make it yours:

```sh
cstl status add qa --before done
cstl status rename review code_review     # its tasks move along
cstl status edit qa --before code_review
cstl status remove rejected --to done
cstl statuses
```

The commands write `statuses` to `workspace.yml`, so the team shares the board. Editing it by hand works too:

```yaml
statuses: [backlog, doing, { name: shipped, closed: true }]
```

Claiming is atomic on one machine: writers take `.cstl.lock` in the context repo, which `cstl init` adds to its
`.gitignore` (run `init` again on an older context repo). Two people on different machines can still claim the same
task until they pull each other's commits.

## Connection roles

A connection says what it is for with `role` (an app's `logs`) and what serves it with `connector` (`opensearch`). The
roles out of the box: `logs`, `metrics`, `traces`, `alerts`, `runtime`, `database`, `docs`, `tracking`, `comms`,
`cost`, `source`, `directory`. Make them yours:

```sh
cstl role add feature-flags --description "where flags are flipped"
cstl role rename comms chat               # app files are updated too
cstl role remove cost --to metrics        # --to only when a role is in use
cstl roles                                # with the apps using each
```

The commands write `roles` to `workspace.yml`; editing it by hand works too:

```yaml
roles: [logs, { name: database, description: where the data is kept }]
```

`cstl check` reports a connection whose role is not on the list, so a typo such as `log` does not pass.

A role can carry skills that tell an agent what it means and how to work with it. Write
`skills/<name>/SKILL.md` in the context repo, then attach it:

```sh
cstl role attach logs reading-logs --do query --when "searching any app's logs"
cstl role detach logs reading-logs
```

`cstl roles` lists each role's skills with their paths, and `cstl how <app> <role>` adds them after the skills of
the connection and of its connector (`"listed_on":"role"`).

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
    connector: opensearch
    info: { index: "orders-*", correlate: trace_id }
    auth: env:OPENSEARCH_TOKEN
    read_only_commands: ["GET /orders-*/_search"]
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

- Only `name` is required in an app. A link needs `to`; a connection needs `role` and `connector`.
- A link says how to call with the same `info`, `auth` and `read_only_commands` a connection has:
  `{ to: pulse, info: "GET /api/report", auth: "env:PULSE_TOKEN", read_only_commands: ["GET /api/report"] }`.
- Defaults: `by: person` (or `scanner`, `agent`), `status: current` (or `stale`, `disputed`), link
  `type: calls`, empty lists.
- `auth` names an environment variable as `env:NAME`. Never put a secret in these files.
- `path` is the app's subdirectory when several apps share a repo.
- Symlinks inside the context repo are not followed: a linked file or directory is not read or written through,
  and `cstl check` reports it.

### What `check` reports

A file that cannot be read or parsed, a listed skill, agent or plugin without a file, an unknown role or column, and
these, each with a `code`. Values are never quoted, only the file and field.

| `code` | Means |
|---|---|
| `unknown_key` | a key nothing reads, such as `conections:`. Connectors and `parties` are free-form |
| `dangling_link` | a link `to` no app name or alias |
| `duplicate_alias` | an alias that is also another app's name or alias |
| `duplicate_repo_path` | two apps with the same `repo` and `path` |
| `unknown_repo` | an app `repo` that is not in `workspace.yml` |
| `unknown_connector` | a `connector` that is not in `connectors` (only when the workspace lists any) |
| `doc_without_target` | a doc with neither `url` nor `path` |
| `possible_secret` | text that looks like a secret |

## Develop

```sh
go test ./...
go vet ./...
gofmt -l cmd internal
```

To release, set `Version` in `internal/model/constants.go`, then push a matching tag (`git tag -a v2.0.0 -m v2.0.0`,
`git push origin v2.0.0`). The `release` workflow tests, builds and publishes the binaries.

Source layout. Calls go one way: `cli` to `routes` to `service` to `store`.

| Directory | Holds |
|---|---|
| `cmd/cstl/` | the entry point |
| `internal/cli/` | argument parsing, help, running the matched route |
| `internal/routes/` | one file per command group: what each command calls |
| `internal/service/` | the logic: `workspace`, `query`, `board`, `graph`, `install` |
| `internal/store/` | data access: `repo` (context files), `indexdb` (all SQL), `codegraph` (codebase-memory-mcp) |
| `internal/model/` | the data types shared by the layers; no I/O |
| `internal/shared/` | hashing, atomic writes, redaction |
| `test/` | the tests, one directory per package |
| `testdata/` | fixtures: context repo, code repos, recorded graph output |

The earlier Python app (web UI, chat, board) is at git tag `python-app`; the TypeScript CLI is in the git history.
