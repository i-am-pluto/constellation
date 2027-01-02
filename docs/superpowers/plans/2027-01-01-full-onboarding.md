# cstl full onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Onboarding records every expected area of an app, shows what is missing, and lets the user review it.

**Architecture:** Keep the layers `cli -> routes -> service -> store`. New behavior goes in new small files. The
agent does detection from the prompt; `cstl` computes gaps, verifies evidence and draws the graph.

**Tech Stack:** Go 1.27, the existing dependencies only, POSIX sh.

**Spec:** `docs/superpowers/specs/2027-01-01-full-onboarding-design.md`

## Global Constraints
- No new Go module dependency. Schema becomes 3; bump `parserVersion` only where a task says so.
- Calls go one way: `cli` to `routes` to `service` to `store`; `model` does no I/O.
- A new file has one responsibility and stays under 300 lines. A file already over 400 lines does not grow.
- No duplicated logic: reuse `shared` redaction, `storedPath`, `NamePattern`. Delete what a change makes obsolete.
- Exported names have a doc comment saying why, not what; follow the style of the surrounding file.
- Every answer is redacted, including output that bypasses `writeJSON`. Never quote file content in a problem.
- Tests live in `test/<package>/`. Done: `gofmt -l cmd internal test` prints nothing, `go vet ./...` and
  `go test ./...` pass.
- Regenerate goldens with `-update` and read the diff. Update `README.md` and `cstl help files` in the same task.
- Work on a branch in a worktree. No push, tag, release or `team-context` edit without the user's approval.

## Execution
- One `implementer` at a time, fresh per task, TDD, one commit per task (eval `commit` namespace).
- After each task a `reviewer` checks the diff for spec compliance and code quality (readability, duplication,
  layering, error paths, tests that would catch a real bug). Critical and Important findings are fixed and
  re-reviewed before the next task.
- Order: Tasks 2-9, 12, 10, 11. Task 1's baseline must be recorded before Task 10.
- After Task 10: `tester` runs the Review Focus cases, then one whole-branch `reviewer` pass.

## Review Focus
- A repo listed in `workspace.yml` is not on this machine: listed as failed (exit 1), healthy links saved, its links kept and marked stale.
- A hostile context repo (names, skill names, evidence paths, labels): nothing escapes the repo or the diagram.
- A custom `roles` list or a schema 2 context repo: still loads; the answer says what is unknown.
- Re-onboarding an app a person edited: their entries are not overwritten without asking.
- A secret in history in a form no rule names: `learn scan` stays on the permission prompt; its answer is shown
  before anything is written.

---

### Task 1: Measurement protocol and baseline

**Files:** create `docs/measurement.md`.

- 10 real debugging or lookup tasks with expected answers written in advance (the user confirms them).
- Each run twice with cstl and twice without (`init.sh --remove`, empty `CSTL_CONTEXT`), fresh sessions,
  alternating order.
- The without arm uses a throwaway `HOME` and harness config dir with no `skills/cstl` and no instruction block,
  `cstl` not on `PATH`, `CSTL_CONTEXT` unset (an empty value falls back to the user config,
  `store/repo/locations.go:71-77`). Confirm `command -v cstl` fails before recording.
- Record tokens, wall time, correctness, wrong commands, user interventions, and context commits per week.
- The baseline is taken before Task 10 changes the prompts and before any app is re-onboarded.

### Task 2: Graph index partial failure (no dependencies)
**Files:** `internal/service/graph/index.go`, `test/graph/cbm_test.go`, `README.md`.

**Signature:** `func retained(old []model.GraphLink, apps []model.LoadedApp, failed map[string]string) []model.GraphLink`. It keeps links whose evidence repo, source app's repo or target app's repo failed.

**Behaviour**
- Save when at least one wanted repo did not fail.
- Saved links are the new links not touching failed repos, plus `retained(...)`.
- Delete failed keys from `heads`, so coverage reports them stale.
- Leave failed repos out of link targets.
- The exit code stays 1.

**Tests**
- `TestOneRepoFailingSavesTheOthers`: a new link between healthy repos is stored, and the failed repo is in `stale_repos`.
- `TestOneRepoFailingKeepsItsPreviousLinks`: the old link is still listed exactly once.
- `TestFailedFirstRunSavesHealthyRepos`: replaces the "never indexed" assertion with graph `stale`, `stale_repos: ["orders"]`.
- Existing all-fail tests are unchanged.

**Amendments (override the text above)**
- In `retained`, an end that is no app but equals a failed repo key counts (`service/query/ownership.go:38-45`).
- Extend `TestOneRepoFailingKeepsThePreviousLinks` (`test/graph/cbm_test.go:236`) instead of adding a twin; the test to replace is at `:247`.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 3: Split `parse.go` (no dependencies)
**Files:** from `store/repo/parse.go`, move origin, evidence, link, connection and fact parsing to `parse_claims.go`, and workspace parsing to `parse_workspace.go`.

Pure move. Existing tests pass unchanged.

- [ ] Move the code; change no behavior
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review

### Task 4: Answer fixes for `how` and `app` (after Task 3)
**Files:** `model/query.go`, `service/query/{how,apps}.go`, `routes/questions.go`, `store/indexdb/write.go`, `store/repo/files.go`, `test/query/how_test.go`, `test/cli/app_test.go`.

**Keys**
- `How` gains `docs` and `deployments`.
- `AppView` gains `HasBody bool` as `has_body`.
- `brief` keeps `confidence`.

**Signature:** `func openable(app *model.App, dirs map[string]string)`, extracted from `view`. It makes doc paths absolute and removes legacy keys; `view` and `reach` both use it.

**Behaviour**
- `how <app> docs` includes `app.Docs`, and `how <app> runtime` includes `app.Deployments`.
- `recorded_roles` includes both.
- Search also indexes `auth`, `read_only_commands` and whole deployments, redacted.
- Bump `parserVersion` to 10, because the indexed search text changes.

**Tests**
- `TestHowDocsAndRuntimeAnswerFromAppFields`: `found` is true with only `docs` or `deployments`, and the path is absolute.
- `TestAnswersCarryConfidence`: 0.5 appears in both `how` and `app`.
- `TestAppSaysItLeftTheBodyOut`: `has_body` is true without `--full`, and absent with `--full` or an empty body.
- `TestSearchFindsAuthCommandAndImage`: each one hits the app.

**Amendments (override the text above)**
- A doc of a repo that is not on this machine keeps its relative path, with a warning naming the repo.
- Update the comment on `model.Match` that says confidence is not returned.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 5: Completeness and new roles (after Task 3, Task 4)
**Files**
- `model/{context,query,constants}.go`
- `store/repo/{parse.go,parse_workspace.go,content.go,load.go,yaml.go,files.go}`
- `service/query/completeness.go` (new), `apps.go`, `miss.go`
- `service/board/roles.go`
- `cli/files.go`

**Keys**
- Workspace role: `expected: true`.
- App file: `not_applicable: { traces: "no tracing" }`.
- `model.Role.Expected` and `RoleUse.Expected` (`expected`).
- `App.NotApplicable map[string]string` (`not_applicable`).
- `AppView.NotRecorded []string` (`not_recorded`).
- `NoMatch.Why` (`why`), and `ReasonNotApplicable = "not_applicable"`.
- `Schema = 3`, `parserVersion` 11.

**Signatures**
- `func Gaps(app model.App, roles []model.Role) []string`: unmet expected roles in list order, then `owners`. A role is met by a connection, a `not_applicable` entry, `Docs` for docs, or `Deployments` for runtime. It returns no role gaps without a readable workspace.
- `func parseNotApplicable(value any, field string) map[string]string`.

**Behaviour**
- Add the `api`, `config` and `external` roles.
- Widen `runtime` to cover deploy and rollback, and `database` to cover schema, backup and restore.
- `roleEntry` must keep `expected`.
- `role rename` also renames `not_applicable` keys.
- `check` reports an unknown role key, and `not_applicable_recorded` when a role has both a connection and a reason.

**Tests**
- `TestNotRecordedListsExpectedRolesAndOwners`.
- `TestNotApplicableRemovesTheGapAndAnswersHow`: `reason` is `not_applicable` and `why` is the text.
- `TestDeploymentsAndDocsSatisfyTheirRoles`.
- `TestCustomRolesDecideWhatIsExpected`.
- `TestRoleAddKeepsExpected`.
- `TestRoleRenameRewritesNotApplicable`: every other byte is unchanged.
- `TestCheckReportsContradictionAndUnknownNotApplicable`.
- `TestConfigVarNamesAreNotRedacted`: `{name: OPENFIT_TOKEN, for: x}` survives `how` and passes `check`.

**Amendments (override the text above)**
- Two parts, each committed and reviewed on its own. A: new roles, `expected`, `roleEntry`, rename/remove, schema. B: `not_applicable`, `Gaps`, `how` misses, `check`.
- No role marked `expected`: `app` warns `no role is marked expected; gaps are not computed`. Test `TestCustomRolesWithoutExpectedSayGapsUnknown`.
- A connection with status `stale` or `disputed` does not meet a role.
- `role rename`/`remove` also visit apps that only have `not_applicable` for the role (`service/board/roles.go:178,200`); `remove --to` moves the key, without `--to` deletes it.
- `docs` and `runtime` are matched by name to `Docs`/`Deployments`, so `role rename`/`remove` refuse these two.
- `recorded_for` counts `Docs` and `Deployments` (`service/query/miss.go:26-28`). Add `model/board.go` (`RoleUse`) to Files.
- Test an app whose only entry is `not_applicable`.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 6: Freshness (after Task 5)
**Files**
- `model/context.go`
- `store/repo/parse_claims.go`, `verify.go` (new), `content.go`, `files.go`
- `testdata/ctx/apps/orders.md`
- `test/cli/golden_test.go`: create the `app.py` files that the fixtures cite, or golden `check` will report them.

**Keys**
- `Origin.Checked string` (`checked`).
- `Evidence.Text string` (`text`) replaces `Hash`.
- Problem codes `missing_evidence`, `stale_evidence`, `missing_doc`.
- `parserVersion` 12.

**Signature:** `func VerifyEvidence(dirs map[string]string, e model.Evidence) (code, message string)`.

**Rules**
- Skip silently when the repo is not on this machine.
- The path must pass `filepath.IsLocal`, cross no symlink, and be a regular file.
- Skip files over 2 MiB.
- A line past the end of the file, or `text` absent from that line, is stale. Say "moved to line N" when the text is found elsewhere.
- Never quote file content.
- `checked` must parse with `time.DateOnly`.

**Tests**
- `TestCheckedIsReturnedAndMustBeADate`.
- `TestCheckReportsMovedEvidenceWithItsNewLine`.
- `TestCheckReportsMissingFileAndShortFile`.
- `TestCheckSkipsReposNotOnThisMachine`.
- `TestEvidenceCannotEscapeTheRepo`: covers `../`, an absolute path, a symlinked file and a symlinked directory. Each is reported, and no content appears in the output.

**Amendments (override the text above)**
- `AppView.Unchecked []string` (`unchecked`): expected roles whose connections have `read_only_commands` and no `checked`. Test it.
- Also update `hash` mentions at `README.md:308` and `store/repo/content.go:49`.
- A doc `path` that is absolute or leaves the repo is reported as `missing_doc` and not opened.
- Test CRLF files, `line: 0`, and `text` without `line`.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 7: Repo-local skill references (after Task 3, Task 4)
**Files**
- `model/context.go`
- `store/repo/{parse.go,content.go,items.go}`, `reposkills.go` (new), `files.go`
- `service/query/how.go`, `service/board/roles.go`

**Keys:** `{ do, skill, when, repo }`, and `Entry.Repo` (`repo`). It is read for skills only, so `repo` on an agent or plugin stays an unknown key.

**Signatures**
- `func FindRepoSkill(repoDir, name string) (string, bool)`: tries `.claude/skills/<name>/SKILL.md`, then `.agents/skills/<name>/SKILL.md`.
- `func LocateEntry(contextDir string, dirs map[string]string, kind string, e model.Entry) model.LocatedEntry`.

**Security**
- The name must match `NamePattern`, and the repo must be a key in `workspace.yml`.
- `storedPath` checks every component below the repo directory for links.
- The file must be regular.
- `cstl` returns only the path. It never installs, indexes or lists these skills.

**Behaviour**
- The dedupe key becomes repo, name and job.
- `check` reports an unknown repo, and a missing file only when the repo directory exists.
- Bump `parserVersion` to 13.

**Tests**
- `TestHowReturnsARepoSkillPath`.
- `TestRepoSkillRefusesLinksAndTraversal`: a linked `.claude`, a linked `SKILL.md`, and `../x` as name or repo.
- `TestRepoSkillFallsBackToAgentsDir`.
- `TestRepoSkillAbsentRepoIsMissingButNotAProblem`.
- `TestSameSkillNameInContextAndRepoBothListed`.

**Amendments (override the text above)**
- `model.Entry.Repo` needs `yaml:"repo,omitempty"`, or a role edit drops it.
- `missingItems` (`store/repo/items.go:367`) must not look in `skills/` for a repo skill.
- `Attach`/`Detach` match on repo as well as name and job (`service/board/roles.go:247,262`). Test `TestRoleEditKeepsRepoSkill`.
- Add `service/query/apps.go` to Files (`connectionMatch` needs the repo dirs).
- The prompt skips repo skills whose names do not match `NamePattern`; one would make the app file unreadable.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 8: Graph export (after Task 2, Task 5, Task 6)
**Files**
- `model/graph.go`
- `service/query/graphview.go` (new), `mermaid.go` (new), `links.go` (`app == ""` means every link)
- `routes/graph.go` (new; move the graph commands out of `upkeep.go`), `routes/flags.go` (`format`)

**Command:** `cstl graph show [app] [--format json|mermaid] [--full]`. It does not need the graph binary.

**JSON**
```
{"nodes":[{"name","missing","external"}],
 "edges":[{"from","to","types":[],"found_in":[],"via":[],"guessed","stale"}],
 "hubs":[{"app","direction":"in|out","apps":[]}],
 "warnings":[],"coverage":{}}
```

**Signatures**
- `func (x *Index) GraphView(app string, full bool) (any, error)`, returning `*model.GraphView` or `*model.NotFound`.
- `func Mermaid(v *model.GraphView) string`.

**Rules**
- One edge per (from, to).
- A row is *sure* if it is current, its confidence is unset or ≥0.8, and it is by a person or has evidence. `guessed` means no row is sure.
- `stale` means a row is stale or disputed, or its evidence fails `VerifyEvidence`.
- A node with 8 or more sure edges in one direction collapses them into a hub. Guessed and stale edges stay visible.
- `--full`, or naming an app, turns collapsing off. Naming an app returns its neighbours only.
- Mermaid uses generated node ids, escaped and redacted labels, dashed lines for guessed edges and a "stale?" label. This path bypasses `writeJSON`, so it must redact itself.

**Tests**
- `TestGraphShowMergesConnectorAndWrittenLinks`.
- `TestGraphShowMarksGuessedAndStale`.
- `TestGraphShowCollapsesHubsUnlessFull`: 8 collapses, 7 does not.
- `TestGraphShowForOneApp`.
- `TestMermaidEscapesHostileNamesAndRedacts`: a `to` containing `"]`, a newline or a token cannot add a statement or leak.
- Goldens `graph-show.json` and `graph-show.mmd`.

**Amendments (override the text above)**
- Two parts. A: all links, JSON, merging, guessed/stale, gaps. B: hubs, Mermaid, redaction.
- An edge is also `stale` when a repo of its evidence or of either end is in `coverage.stale_repos`. Test it.
- Nodes carry `not_recorded`, shown in the Mermaid label. `missing`: link target with no app file. `external`: app with no `repo`.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 9: Secret filter and `learn scan` (no dependencies)
**Files**
- `shared/redact.go`
- `model/learn.go` (new), `store/history/history.go` (new), `service/learn/scan.go` (new)
- `routes/learn.go` (new), `routes/{commands,flags}.go` (`match`, reuse `from`)
- `test/learn/scan_test.go` (new), `test/shared/redact_test.go`

**Command:** `cstl learn scan [--from claude,codex,omp,pi,shell] [--match <text>]`. It is a permission-**ask** command.

**Signatures**
- `func Files(home string, sources []string) ([]File, error)`, honouring `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `PI_CODING_AGENT_DIR`.
- `func EachLine(path string, fn func([]byte)) (skipped int, err error)`.
- `func Scan(req model.ScanRequest) (model.ScanAnswer, error)`.

**Answer:** `{"commands":[{"command","count","sources":[]}],"dropped":0,"skipped_lines":0,"truncated":false}`, at most 150 commands.

**Behaviour**
- Stream the files and check for a program name before decoding a line.
- Walk every JSON string, including JSON nested inside a string.
- Join backslash continuations.
- A command starts at the beginning of a line or after `;`, `&&` or `|`.
- **Drop** a whole command if `RedactCounting` matches, or it has `docker login -p`, `sshpass -p`, `mysql -p…`, `redis-cli -a`, `-u user:pass`, a cookie header or an `ntfy.sh/<topic>` URL.
- Add to shared redaction: `sig`, `signature`, `X-Amz-*` and `X-Goog-Signature` query values, and Slack and Discord webhook paths.

**Tests**
- `TestScanKeepsTheWholeQuotedSSHCommand`, including the doubly encoded Codex form.
- `TestScanDropsSignedURLWebhookAndLoginPassword`: table-driven, and no secret substring appears anywhere in the output.
- `TestScanKeepsHarmlessTokenMentions`: `kubectl get secret`, `$TOKEN` and `docker run -p 80:80` are kept.
- `TestScanReadsOnlyChosenSources`.
- `TestScanSurvivesOversizeAndBrokenLines`.
- `TestRedactSignedURLsAndWebhooks`.

**Amendments (override the text above)**
- Two parts. A: shared redaction (changes every answer). B: `learn scan`.
- Programs: ssh kubectl helm spark-shell spark-submit psql mysql mongosh redis-cli airflow argo docker curl gh aws gcloud az vercel terraform journalctl systemctl. `--match` filters within them.
- Split on `;`, `&&`, `|` only outside quotes; skip leading `NAME=value`; numeric `-u 1000:1000` is not a secret.
- Tests: pipe inside ssh quotes, env prefix, numeric `-u`, no history found. Add `README.md` to Files.
- Part A also redacts vendor token shapes `shared/redact.go` does not match today: Stripe `sk_live_`/`rk_live_`, Google `AIza`, `npm_`, Hugging Face `hf_`, SendGrid `SG.`. Take only the anchored-prefix patterns from gitleaks `config/gitleaks.toml` (no generic or entropy rules: redaction runs on every answer), with its MIT notice and copyright beside them. Table cases in `test/shared/redact_test.go`, with fake tokens joined from two literals so push protection does not flag them. No gitleaks dependency or binary; the other drop rules above still apply.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review

### Task 10: Prompts and install (after Task 2, Tasks 4-9)
**Files**
- `plugin/cstl/{SKILL.md,instructions.md}`, plus new `onboard.md` and `learn.md`
- `install.sh`: `cp "$src"/plugin/cstl/*.md "$src/plugin/cstl/init.sh"`. The glob also works against an older tag that lacks the new files.
- `README.md` (allow `graph show`, ask for `learn scan`), `test/install/install_test.go`

**Learn flow:** ask which sources → `cstl learn scan` → `--match` for follow-up → check against code → show grouped by app → write only what is accepted.

**Tests**
- Install test: `onboard.md` and `learn.md` exist in each harness's skill directory.
- Piped-install test: its fake tag includes them.

**Review:** read the prompts against the line budgets, then do one real onboarding of a small app.

Follow the "Prompt design" section of the spec, including its "Visual review" section and line budgets. Before
running `read_only_commands` that came from the context repo (re-onboard), show them to the user.

**Amendments (override the text above)**
- Two parts. A: prompts and install (`test/install/install_test.go:133` needs the new files). B: acceptance run below.
- A command that fails loses its old `checked`; `update` refreshes `checked` after a recorded command succeeds.
- Never cite as `evidence.text` a line holding a credential.
- The preview lists relevant repo or user agents and plugins as "found, not linked".
- The detection table has a row: `catalog-info.yaml` (Backstage) gives `owners`, description and `links` from `dependsOn`/`consumesApis`, each confirmed with the user. Prompt only, no importer code.
- B onboards two different stacks into a copy of the context repo: `openfit`, and one with no HTTP or DB.

- [ ] Add the install test cases; see them fail
- [ ] Write `onboard.md`, `learn.md`; shrink `SKILL.md`, `instructions.md`; update `install.sh`, `README.md`
- [ ] `go test ./test/install/...` passes; check the line budgets with `wc -l`
- [ ] With the user: one real onboarding of a thin app (`openfit`) against a copy of the context repo
- [ ] Commit, then task review; fix and re-review


**Acceptance (part B; `APP` set, `CSTL_CONTEXT` a copy)**
```sh
cstl app $APP | jq -e '.found and (.app.owners|length>0) and ((.app.not_recorded//[])|length==0)'
for r in $(cstl roles | jq -r '.roles[]|select(.expected)|.name'); do
  cstl how $APP $r | jq -e '.found or .reason=="not_applicable"' >/dev/null || echo "FAIL $r"; done
cstl app $APP | jq -e '(.app.unchecked//[])|length==0'
cstl check | jq -e --arg f apps/$APP.md '[(.problems//[])[]|select(.file==$f)]|length==0'
cstl graph show $APP | jq -e --arg a $APP 'any(.nodes[];.name==$a)'
```
Then one question per expected role plus owners, callers and callees, expected answers written first, each in a
fresh session in the app repo. Pass: each answer is correct or says why it is not recorded or not applicable; no
invented value, no state-changing command.

### Task 11: Team data rollout (needs the user's approval)

- Add `postgres` and `pulse` connector skills to `team-context`; the postgres one states "never raw SQL".
- Re-onboard one pilot app, review its sheet and graph, then the rest.
- Run `docs/measurement.md` again and compare with the baseline.

### Task 12: `cstl verify` (after Task 6, Task 9; before Task 10)

**Files:** create `internal/service/verify/verify.go`, `internal/routes/verify.go`, `test/verify/verify_test.go`; modify `internal/routes/commands.go`, `README.md` (permission rules: `cstl verify run` is **ask**).

**Commands**
- `cstl verify <app>`: runs nothing. Answers `{"app","commands":[{"command","role","to","runnable","why"}]}` from the app's connections and links.
- `cstl verify run <app> <command>`: runs that one command. Answers `{"app","command","exit_code","ok","duration_ms","output","truncated","timed_out"}`.

**Rules**
- `<command>` must equal a recorded `read_only_commands` entry of that app byte for byte; anything else is `not_found` and nothing runs.
- No shell: split into argv honoring quotes only. An unquoted `| & ; < > $ ( ) \``, a backslash or a newline makes it `runnable: false` with `why`. So does a `[redacted]` form or a program not on PATH.
- stdin empty, 30 s timeout that kills the process group, output (stdout and stderr) capped at 4 KiB from the end and redacted. `command` is redacted in answers.
- `cstl` does not write files here; the agent sets `checked` after reading the output.
- The prompt (Task 10) uses `verify run` for recorded commands and never adds it to an allow list.

**Tests**
- `TestVerifyListsWithoutRunning` (a command that would create a marker file leaves none).
- `TestVerifyRunsOnlyTheExactRecordedCommand` (an appended argument, another app's command).
- `TestVerifyRefusesShellSyntax` (pipe, `;`, `$(...)`, newline; no marker file).
- `TestVerifyTimesOutAndKillsChildren`, `TestVerifyRedactsAndTruncatesOutput`, `TestVerifyReportsNonZeroExit`.

- [ ] Write the tests named above; run them and see them fail
- [ ] Implement the smallest change that passes them
- [ ] `gofmt -l cmd internal test`, `go vet ./...`, `go test ./...` are clean
- [ ] Commit, then task review; fix and re-review
