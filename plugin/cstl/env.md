# cstl env

Goal: `<context>/environment.md` says how the team's deployments are laid out, once for all apps. Record what the
repos and the user show; never guess. Format: `cstl help files`.

## 1. What is there

`cstl env`. `found` true: change only what is wrong or missing, and ask before changing what a person wrote.
`file_broken`: `cstl check` says why.

## 2. Detect

Look in the current repo, and in the repos of `workspace.yml` or a deployment repo the user names.

| Look at | Tells |
|---|---|
| Argo CD `Application`/`ApplicationSet`, Flux | targets, and where the list lives |
| Helm values or kustomize overlays per environment | level names and values |
| CI deploy matrix, pipeline stages | levels, rollout order |
| Terraform or Pulumi workspaces and modules | regions, cells, clusters |
| an inventory file or service (`clusters.yaml`) | the targets and their labels |
| README, runbooks | the team's own words for the levels |
| kubeconfig context names (`kubectl config get-contexts -o name`) | clusters. Ask first |

Every label a deploy selector uses is a level too, even if it is not a layer (`role: web`): without it a
placement selects too much. Leave out decommissioned targets and name them in the preview.

## 3. Ask

One numbered batch, only for what detection left: what the levels are called, from the widest; where the full list of
targets lives (written here, or a system to ask and how); how a change rolls out. "We have no environments" is an
answer: stop and write nothing. One level is fine.

## 4. Preview, then write

Show the file with where each part came from, and wait for approval. Never put a secret in it: `source.auth` is
`env:NAME`. Values are text, so quote numbers. Use values that are safe in a command (letters, digits, `.`, `_`, `-`); for a
context name like an EKS ARN, ask the team for a short alias.
`source` takes `info` and `auth` only. The body says in prose how deployment and rollout work.

## 5. Done when

`cstl check` has no problem in it and `cstl env` answers `found`. Then offer to set `placement` for the apps that
have none (`onboard.md`, step 2a). Save as in `SKILL.md`. It decides what commands run for every app: tell the user.
