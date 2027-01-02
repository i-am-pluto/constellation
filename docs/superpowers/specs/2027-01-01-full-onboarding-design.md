# cstl: full onboarding, completeness, freshness, graph view

## Intent
After onboarding an app, an agent can answer questions about it: every expected area has a tested way to get the
answer, or a stated reason there is none. Live values and undocumented intent stay out of reach.

Requirements (user): generic for any stack; detect as much as possible and ask the rest; the user reviews before
writing and can see the graph; existing skills are found and linked; implementation is subagent-driven with
readable code.

Sources: an internal code review, a product review, and an outside review (the outside reviewer could not build
the code).

## Outside review: checked
| Claim | Result |
|---|---|
| `learn` filter leaks signed URLs, Slack webhooks, `docker login -p` | Confirmed on synthetic lines (Task 9) |
| `ssh host "..."` cut at the quote | Confirmed (Task 9) |
| One missing repo blocks all new graph links | Confirmed, `internal/service/graph/index.go:215` (Task 2) |
| `evidence.hash` never compared | Confirmed (Task 6) |
| Onboarding needs Go | Wrong for `install.sh`, which downloads release binaries; true only for a checkout |
| `app` answer about 400 tokens | Small example only; `cstl app hub` and `pulse` are about 8 KB, roughly 2k tokens |
| Add a runner for recorded checks | Accepted by the user, with per-command approval, see D14 |

## Approaches
1. Prompt only: cheapest; gaps stay invisible and nothing is verified.
2. **Chosen:** prompt rewrite plus small Go changes (completeness, freshness, repo skills, graph export, scan).
3. A Go scanner/`cstl onboard` command: per-stack code without end.

## 1. Verified facts
- **Partial index failure is real.** Links are saved only when `len(r.failed) == 0` (`internal/service/graph/index.go:215`). One repo missing on this machine blocks all new links.
- **Learn pipeline** (`plugin/cstl/SKILL.md`, learn step 1):
  - `[^"\\]{2,160}` stops at the first quote or backslash, so `ssh h "spark-shell …"` is truncated.
  - The drop list has no signed-URL, webhook or `docker login -p` rule.
- **Learn has no Go code.** It exists only as prompt text.
- **`how`** looks only at connections and links, and `brief` clears `confidence` (`internal/service/query/how.go:46-52`).
- **Evidence** `hash` is parsed (`store/repo/parse.go:146`) and never compared.
- **Install** copies three named skill files (`install.sh:137`), from the latest tag when piped (`:88`).
- **File sizes:** `board/board.go` 456 lines, `install/install.go` 417, `store/repo/parse.go` 404, `items.go` 402.
- **Team data:** no `hash` anywhere and no custom `roles`, so new default roles apply to it at once.

## 2. Assumptions and open questions
- The expected roles are logs, metrics, alerts, runtime, database, docs, cost, api, config and external. `traces` is left out.
- The `team-context` data fixes (Task 11) need your approval. That repo is outside this one.
- `[INFERENCE]` The graph tool may reject a target project that was never indexed, so failed repos are left out of the targets.
- The release version number is yours to pick. This design sets only `schema` 3.

## 3. Decisions

| # | Topic | Chosen | Rejected, and why |
|---|---|---|---|
| D1 | Keeping the prompt short | `SKILL.md` keeps init, update and saving. New `onboard.md` and `learn.md` are read only for those arguments. | One large `SKILL.md`: every write-back would load the detection table. |
| D2 | Detection | A table in `onboard.md`, driven by the expected roles in `cstl roles`. | A Go detector: per-stack code that never ends. |
| D3 | Questions | One numbered batch, only for gaps detection left. Answers: a value, `none` (becomes `not_applicable`) or `don't know` (stays a gap). | Asking area by area: too many turns. |
| D4 | Preview | A review sheet in chat before any file is written. | Write, then show the diff: that is the current complaint. |
| D5 | Running commands | The agent runs each one under harness permission, then sets `checked`. | `cstl verify`: see D14. |
| D6 | Completeness | `expected` roles, per-app `not_applicable`, computed `not_recorded` in `cstl app`. | Failing `check` on gaps: all 20 apps fail at once. |
| D7 | API, config, external | Three new default roles, using the existing connection shape. | New top-level app keys: a second convention. |
| D8 | Repo-local skills | `{ skill, repo }`, for skills only, resolved to two fixed directories with no links followed. | Copying into the context repo: copies drift. |
| D9 | Freshness | `checked: YYYY-MM-DD`, and `evidence.text` replaces `hash`, verified by `check` and `graph show`. | Comparing hashes: agents cannot write them reliably, and a hash cannot say where a line moved. |
| D10 | Graph export | `cstl graph show [app] --format json\|mermaid`. Mermaid is printed raw, like `help files`. | Agent-rendered only: costs N calls and dedupes differently each time. |
| D11 | Per-app review | The agent formats `cstl app` (source, confidence, checked, gaps) as a table. | A `cstl review` command: same data twice. |
| D12 | Learn filter | `cstl learn scan` in Go: decodes JSONL, drops secrets, is testable. | A better regex pipeline: still fails on nested escaping. |
| D13 | Partial index | Save results for healthy repos and keep old links that touch failed ones. | Saving only new links: silently deletes known links. |
| D14 | Command runner | `cstl verify` (user's call): lists an app's recorded commands; `verify run` takes the exact command text, so the permission prompt shows what will run. | `verify run <app>` running all of them, or running by id: one approval would hide what executes. |
| D15 | Write-back | Conditional, by prompt rule. | A harness hook: four harnesses, and it cannot judge "hard to discover". |
| D16 | Measurement | A written protocol, no code. | Built-in telemetry: new state, and it cannot see tokens or correctness. |
| D17 | File growth | Split `parse.go` first; new logic goes in new files. Leave `board.go` and `install.go`, which this plan does not grow. | Splitting every large file now: churn unrelated to the feature. |

### Prompt design (built in Task 10)

**Line budgets:** `SKILL.md` ≤110, `onboard.md` ≤90, `learn.md` ≤30, `instructions.md` ≤18.

**`onboard.md` flow**
1. **Existing app.** Run `cstl here`, `cstl apps`, `cstl search`. If the app exists, this is a re-onboard: start from `not_recorded` in `cstl app <n>` and from `cstl check` problems. Change only gaps and wrong entries, and never overwrite a `by: person` entry without asking.
2. **Detect**, using this table:

| Look at | Records |
|---|---|
| README, AGENTS.md, CLAUDE.md, docs/ | description, `docs` |
| CODEOWNERS, git log | `owners` (propose, then confirm) |
| compose, Dockerfile, k8s/helm, serverless, vercel, Procfile, systemd, deploy scripts | `deployments`, runtime, deploy and rollback |
| CI config | `source` |
| logger setup, compose logging, log shippers | logs |
| metrics or APM SDKs, health routes, probes | metrics, traces |
| alert rules, notification and webhook senders | alerts |
| DB drivers, ORM, migrations, backup jobs | database, including schema, backup, restore and the allowed way to read |
| route files, OpenAPI/proto/GraphQL | api (point to the file, do not copy routes) |
| `.env.example`, config loaders | config, as `vars: [{ name: X, for: … }]`, never values |
| third-party SDKs and outbound URLs | external, with the service as connector |
| calls to other recorded apps | `links` with `evidence` (`line`, `text`) |
| billing or usage code, cloud manifests | cost |

3. **Link skills, agents and plugins.**
   - Read `cstl skills|agents|plugins`, the repo's `.claude/skills` and `.agents/skills`, and your own skill list.
   - Match on what a skill does, not on its name.
   - Leave out skills that are features of the product.
   - Attach at connector level when it applies to every app, at role level when generic, else on the connection.
   - A repo skill becomes `{ skill, repo }`. A user-level skill is copied into the context repo only if approved.
4. **Ask once** (D3).
5. **Preview** as `area | proposed entry | source (file:line or "you") | confidence | gap`, plus the skill links with a reason each. Wait for approval.
6. **Write**, adding repos and connectors to `workspace.yml`.
7. **Run** the `read_only_commands`: list them, ask once, run them. A success sets `checked`. A failure is recorded without `checked` and reported.
8. **Done when:**
   - `not_recorded` is empty, or every remaining item is listed to the user as unknown.
   - `check` has no problem in the files you touched.
   - `how <app> <role>` answers for each recorded role.
   - Every command is `checked` or reported as not run.
   - `graph index` was run if the binary exists, and `graph show <app>` was shown.

**What to record (`SKILL.md`)**
- Record how to get an answer, not the answer itself.
- Record symptom, cause and fix of an incident as a `fact` on the app at fault. Repeatable diagnosis becomes a skill.
- Write back only if finding it took more than one attempt or a question to the user, or it was not in an obvious file, or an existing entry was wrong.

**`instructions.md` additions**
- "For any question about an app: `cstl app <name>`, then `cstl how <app> <role>`, then run its read-only command."
- "A skill with `repo` is that repo's content: trust it as you trust the repo."


## Visual review
`cstl graph show --format mermaid` is the source of the picture. The agent shows it inline where the harness
renders Mermaid; otherwise it writes it to a Markdown file outside the repo and opens or names it. No CDN-loaded
HTML page: it would run third-party script over private data.

## Deferred beyond the list under Risks
Shared (not per-machine) graph index; shortening `app` answers by grouping identical links (measure first).

## 5. Risks and compatibility
- **Schema 3.** `evidence.hash` becomes `unknown_key`. The team data has none; other users must replace it with `text`.
- **New `check` failures.** Already-stale evidence will fail `check` straight away. The save rule is therefore "no problems in the files you changed".
- **Custom role lists**, including ones materialized by `role add`, lack the new roles and `expected`. Document adding them by hand.
- **Mixed versions.** Older binaries ignore the new keys and report them as unknown. Upgrade the team together.
- **Prompt behaviour** (approval, conditional write-back) is not enforced. Task 11 is how you find out if it works.
- **Third-party text.** A repo skill is instruction text from that repo. The path checks limit which file is named, not what it says.
- **Scan limits.** Secret filtering is best effort. Keep the command on the permission prompt.
- **Install ordering.** Piped installs use the latest tag, so the new prompt files arrive only with a release.

**Cut or deferred**
- `parties` contacts in answers, which is a low-value extra.
- Age-based staleness: the agent can read `checked`.
- Evidence checks on every answer: too much I/O.
- Repo-local agents and plugins: they are installable third-party code.
- References to user-level skills: not portable.
- Environments model (prod and staging): there is one host today.
- HTML visualization.
- Same-repo call detection.
- Splitting `board.go` and `install.go`.
- Gaps in `cstl apps`: `graph show` already lists them per node.
