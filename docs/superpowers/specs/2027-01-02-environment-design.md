# Environment: set up once, each app onboards into it

## Intent

cstl cannot say how a team's deployment works or where an app runs, so agents cannot automate deploys, debugging
or checks without being told each time. Example, not a fixed model: 4 stabilities, each with cells in several
regions, each cell with several clusters, and an app on only some of them.

## Goals

- A team describes its environment once, in its own terms, in a step separate from app onboarding.
- Each app records its own way of sitting in it.
- Both steps detect first, then ask. Neither guesses.

## Non-goals

Several environments per context repo (there is usually one). cstl deploying. A sync job or cached inventory.
A graph per environment.

## Environment: `environment.md` in the context repo

```markdown
---
levels: [stability, region, cell, cluster]   # any names, any depth
targets:                                     # optional when the list lives elsewhere
  - { stability: prod, region: eu, cell: eu-1, cluster: k8s-eu-1a }
source:                                      # optional: where the full list lives
  info: how to ask the inventory or CD system
  auth: env:INVENTORY_TOKEN
---
How deployment works here, rollout order included, in prose.
```

Only `levels` is required: distinct names matching `^[a-z][a-z0-9_-]*$`, `window` excluded. Target values are text
(quote numbers). A target may leave levels out. `source` has no commands: it belongs to no app, so `verify` could
not run them. Setup is `/cstl env`: detect (Argo CD, Helm values, CI deploy matrix, Terraform; kubeconfig context
names only with permission), preview with sources, ask for gaps, write after approval. `cstl env` prints it.

## App: `placement` in `apps/<name>.md`

Exactly one of:

```yaml
placement:                       # listed
  targets:
    - { where: { stability: [prod], cluster: [k8s-eu-1a] }, info: "namespace shop" }
placement:                       # looked up
  lookup: { info: "app orders-svc in the inventory", read_only_commands: ["..."] }
placement: { none: "runs on a laptop" }
```

`where` is required; each value is a non-empty list. Levels combine with AND, values with OR. `where: {}` is every
target. A level the environment does not declare, or a target without the named level, matches nothing, so a typo
never widens. Placement says where; how to deploy stays on the `runtime` connection. It does not close the
`runtime` gap.

App onboarding gets one step: with an `environment.md`, detect this app's placement, preview, ask for gaps.
Without one, offer `/cstl env` and continue. Onboarding of an app does not edit the environment.

## Answers

- `cstl how <app> runtime`: adds placement, each entry with the targets it matched.
- `cstl graph show`: each node carries its placement; Mermaid writes it in the node.
- `cstl search` finds the environment and placements.
- `cstl check`: unreadable file, unknown key, secret, undeclared level, repeated target, a `where` value that no
  target has, placement targets without listed targets.
- `environment.md` is part of the index fingerprint. Schema 4. `deployments` stays. cstl 2.2.1 reports `placement`
  as an unknown key, so a team upgrades before committing one.

## Commands per target

A `read_only_commands` entry may hold `<level>` for a declared level. All other text is literal, braces included;
only an app that has a placement also has any other `<name>` but `<window>` refused, so a typo never runs as text.
It expands once per distinct combination of the levels it uses, over the targets that the recording app's placement
matches (a dependency's commands use the dependency's placement). `verify`, `verify run` and loops share this one
expansion, and the expanded text passes the same checks as any recorded command; `verify run` takes it byte for
byte. `app` and `how` show the entry as written.

An entry is listed once as not runnable, with the reason, and skipped by loops, when: there is no listed placement
or matching target; a target lacks a used level; a value does not match `^[A-Za-z0-9][A-Za-z0-9._-]*$` (so it
cannot add an argument or break quoting); a placeholder is in a flag before any `=`, or the command has an unquoted brace; the command with a
placeholder does not start with a plain program name (an assignment, a wrapper or a shell) or holds `$`, a backslash
or a backquote; it would expand to more than 200 commands; or `environment.md` cannot be read. A loop allows at most 200
commands and lists the rest as skipped. `lookup` commands are listed by `verify` (`"for":"placement"`), are not
expanded and are not used by loops. `checked` on a templated entry means it worked on at least one target.
`environment.md` now affects what runs for every app: review it like code.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| A | Record every target and placement | works offline, goes stale |
| B | Record only how to ask | accurate, needs that system |
| **C** | Either, per team and per app | two paths to build and test |

C: teams differ and apps differ within a team. Nesting this under a Kubernetes connection was rejected: the levels
sit above clusters, are shared by all apps, and need not be Kubernetes.

## Added before 2.3.0

- `except` on a target entry: values left out; a target without that level, an undeclared level, or a value no listed
  target has, leaves nothing selected by that level.
- `where` on a connection narrows the placement for its commands.
- `by`, `checked`, `evidence` on `placement`.
- `$NAME` is allowed in a templated command when a placeholder does not follow it; values may hold `:` and `/`, not `..`.
- `check`: `unfillable_command`. `verify <app> [role|app]`. `apps --on level=value`. A scheduled run says when it is
  outdated. Mermaid shows three values of a level.
