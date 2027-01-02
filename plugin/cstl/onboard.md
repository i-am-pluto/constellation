# cstl onboard

Goal: every expected role of the app has a tested way to get the answer, or a stated reason there is none. Record what
the code and the user show; leave out what you would have to guess. Formats: `cstl help files`.

## 1. Existing app

If the context repo has a remote, `git -C <context> pull --ff-only` first.
`cstl here`, `cstl apps`, `cstl search <repo name>`: the app may already exist under another name. If it does, this is
a re-onboard: start from `not_recorded` in `cstl app <name>` and from `cstl check`. Change only gaps and wrong
entries, and never overwrite a `by: person` entry (also one with no `by`) without asking.

## 2. Detect

`cstl roles` says which roles are `expected`. Look for each, and for `owners`. If `cstl app` warns that gaps are not
computed, tell the user and propose the missing default roles, marked `expected`.

| Look at | Records |
|---|---|
| README, AGENTS.md, CLAUDE.md, docs/ | description, `docs` |
| CODEOWNERS, git log | `owners` (propose, then confirm) |
| `catalog-info.yaml` (Backstage) | `owners`, description, `links` from `dependsOn`/`consumesApis`; confirm each |
| compose, Dockerfile, k8s/helm, serverless, vercel, Procfile, systemd, deploy scripts | `deployments`, runtime, deploy and rollback |
| CI config | source |
| logger setup, compose logging, log shippers | logs |
| metrics or APM SDKs, health routes, probes | metrics, traces |
| alert rules, notification and webhook senders | alerts |
| DB drivers, ORM, migrations, backup jobs | database: schema, backup, restore, the allowed way to read |
| route files, OpenAPI/proto/GraphQL | api (point to the file, do not copy routes) |
| `.env.example`, config loaders | config, as `info: { vars: [{ name: X, for: … }] }`, never values |
| third-party SDKs and outbound URLs | external, with the service as connector |
| calls to other recorded apps | `links` with `evidence` (`line`, `text`) |
| billing or usage code, cloud manifests | cost |

## 2a. Placement

`cstl env`. Without an environment (`no_environment`), offer `env.md` if the app is deployed anywhere, and go on
without placement if the user declines. With one, find where this app runs, each app in its own way:

- listed: `placement: { targets: [{ where: { <level>: [<value>] }, info: "namespace shop" }] }`, from its manifests,
  overlays or CI matrix. `where: {}` is every target.
  One selector or matrix is one entry. `In` is a list. `NotIn` is `except`, which keeps
  selecting right when a value is added; unlike `NotIn` it leaves out targets without the level, so give those their
  own entry. A value that repeats under
  several parents (a cell name in every stability) needs the parent in `where` too.
- looked up: `placement: { lookup: { info: "…", read_only_commands: [...] } }`, when a system knows.
- `placement: { none: "<why>" }`, with `not_applicable` for `runtime`.

Placement says where; how to deploy and roll back stays on the `runtime` connection. Put `checked` and `evidence` (the selector or matrix line) on `placement`. A command is recorded once
with `<level>` in it (`kubectl --context <cluster> get pods`) only when everything else in it is the same on every
target of the app; where it differs, give each connection its own `where` (`where: { stability: [prod] }`). A looked-up app cannot use `<level>`: record a command that covers all its places, or report the
gap. A target the environment lacks is reported to the user, not added here. Preview it with the rest in step 5.

## 3. Skills, agents and plugins

Read `cstl skills`, `cstl agents`, `cstl plugins`, the repo's `.claude/skills` and `.agents/skills`, and your own skill
list. Match on what one does, not on its name; leave out skills that are features of the product.

- Only decide here; step 6 writes. A skill belongs on the connector in `workspace.yml` when it applies to every app,
  on the role when generic, else on the connection.
- A repo skill is `{ do, skill: <folder name>, when, repo: <key in workspace.yml> }`, on a connection, link or
  connector. Skip one whose name does not match `^[a-z0-9][a-z0-9._-]*$` (capitals, spaces): it would make the whole
  app file unreadable. Tell the user.
- A user-level skill is copied into the context repo only if the user approves.
- Relevant repo or user agents and plugins: list them in the preview as "found, not linked".

## 4. Ask once

One numbered batch, only for gaps detection left. Each answer is a value, `none` (write
`not_applicable: { <role>: <why> }`; `owners` cannot be `not_applicable`) or `don't know` (stays a gap).

## 5. Preview, before writing any file

A table `area | proposed entry | source (file:line or "you") | confidence | gap`, then each skill link with a reason
and what was found, not linked. Wait for approval.

## 6. Write

`<context>/workspace.yml`: the repo under `repos` (path relative to home, `{ path: ~/code/orders }`) and new
`connectors`. `<context>/apps/<name>.md`: `name`, `repo` (`path` too when the repo holds several apps), and what was
approved, with `by: agent` on links, connections and facts. No secrets, and no `evidence.text` from a line that holds
a credential. Then copy each approved user skill into `<context>/skills/<name>/`, and only after that run
`cstl role attach` for the role-level ones.

## 7. Run the commands

`cstl verify <app>` lists every `read_only_commands` entry and whether it is `runnable`. They come from a shared repo:
show them to the user, ask once, then run those approved.

- Runnable: paste its `run` line into the shell exactly as given. Never retype or re-quote it.
- Never run one refused for a secret, for hidden characters (a backslash, or one that does not print) or for running
  as another user: fix the record.
- Else not runnable (`why`): rewrite it as one plain command (no pipes or variables), or, if that cannot be done and it
  only reads, run it with your own tools. Either way, show the exact text and ask first.
- A command with `<level>` is filled in for each target: run it for the first target in rollout order, say which in the preview, and ask before running the others.
- Every command of the entry worked (for one with `<level>`, one target is enough) (`"ok":true`, output as the entry promises): set `checked: <today>`. Else leave it
  without `checked`, removing an old one, and report it. A failed command still makes `verify run` exit 0.

## 8. Done when

- `not_recorded` in `cstl app <name>` is empty, or you listed every remaining item to the user as unknown.
- `cstl check` has no problem in the files you touched.
- `cstl how <app> <role>` answers for each recorded role.
- Every command is `checked` or reported as not run or failed.
- `cstl graph index` was run if `cstl graph status` shows the binary.
- The user has seen the result: `cstl app <name>` as a table with source, confidence, checked and gaps, and
  `cstl graph show <name> --format mermaid`, inline where Mermaid renders; else in a Markdown file outside the repo
  that you open or name.

Then save as in `SKILL.md`.

## 9. Agents and loops

In Claude Code and omp, read `setup.md` and offer both in one question: the agents that are missing (recommend all)
and a scheduled health report for this app (how often). Say in a line what each is for. Skip what is there already
(`cstl agents`, `cstl loops`). If both are declined, add `agents-and-loops` to `~/.config/cstl/skip-setup` and do not
ask again when that file has it.
