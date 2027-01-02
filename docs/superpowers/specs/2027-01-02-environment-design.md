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
order: { stability: [canary, beta, prod] }   # rollout order, optional
targets:                                     # optional when `source` answers
  - { stability: prod, region: eu, cell: eu-1, cluster: k8s-eu-1a }
source:                                      # optional: where the full list lives
  info: how to ask the inventory or CD system
  auth: env:INVENTORY_TOKEN
  read_only_commands: ["..."]
---
How deployment works here, in prose.
```

Only `levels` is required. A target names a value for some or all levels. Setup is `/cstl env`, run once and
again to change it: detect (Argo CD, Helm values, CI deploy matrix, Terraform; kubeconfig context names only with
permission), preview with sources, ask for gaps, write after approval. `cstl env` prints it.

## App: `placement` in `apps/<name>.md`

Each app uses what fits it:

```yaml
placement:                       # listed
  targets:
    - { where: { stability: [prod], cluster: [k8s-eu-1a] }, info: "namespace shop, deployed by Argo CD" }
# or
placement:                       # looked up
  lookup: { info: "app orders-svc in the inventory", read_only_commands: ["..."] }
# or
placement: { none: "runs on a laptop" }
```

`where` matches targets: levels are combined with AND, values of a level with OR, and a level left out matches
all. How to deploy and roll back stays on the `runtime` connection and its skills.

App onboarding gets one step: if `environment.md` exists, detect this app's placement, preview it, ask for gaps. If
it does not, say so, offer `/cstl env`, and continue without placement. Onboarding never edits the environment; a
target that is missing there is reported.

## Answers

- `cstl how <app> runtime`: adds the matched targets, or the lookup.
- `cstl graph show`: each node carries its placement. The Mermaid output is unchanged.
- `cstl check`: unknown level, `where` that matches no listed target, unknown key, secret.
- Existing context repos work unchanged. `deployments` stays. The schema version goes to 4.

## Commands per target

A `read_only_commands` entry may hold `{cluster}` or any other level name in braces. `cstl verify <app>` lists one
expanded command per matched target, and `verify run` accepts only those, byte for byte. Values come only from
listed targets and must match `^[A-Za-z0-9][A-Za-z0-9._-]*$`, so a value cannot add an argument or a flag. Looked-up
values are not substituted. A scheduled loop copies the expanded list when it is scheduled.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| A | Record every target and placement | works offline, goes stale |
| B | Record only how to ask | accurate, needs that system |
| **C** | Either, per team and per app | two paths to build and test |

C: teams differ and apps differ within a team. Nesting this under a Kubernetes connection was rejected: the levels
sit above clusters, are shared by all apps, and need not be Kubernetes.

## Left to the builder

Go types, index storage, problem codes, wording of `env.md` and of the `onboard.md` step.
