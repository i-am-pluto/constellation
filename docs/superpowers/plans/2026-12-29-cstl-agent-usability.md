# cstl Agent Usability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A coding agent gets answers from `cstl` that are safe, honest about gaps and machine-handleable.

**Architecture:** Keep `cli -> routes -> service -> store`. Additive fixes first (tasks 1-8), then one breaking release with all renames and error codes (tasks 9-10), then context data (task 11).

**Tech Stack:** Go 1.27, SQLite index, tests under `test/<package>/`.

**Spec:** `docs/superpowers/reviews/2026-12-29-cstl-review.md`

## Global Constraints
- Every command prints one compact JSON value on stdout; no prompts.
- No secret value in any answer, error or `check` output.
- Breaking changes only in tasks 2 and 9, without aliases; update README, tests, `~/code/CLAUDE.md` and context files in the same change.
- Bump `parserVersion` whenever the parsed or indexed shape changes (tasks 1, 3, 5, 6).
- Each task: write the named tests, see them fail, implement, `go test ./... && go vet ./...` and `gofmt -l cmd internal` empty, commit.

## Decisions to confirm (default in parentheses)
1. Context order becomes `--context`, `CSTL_CONTEXT`, user config, ancestor `workspace.yml` (yes; simpler than a trust list).
2. One breaking rename release (yes; consumers are README, tests, CLAUDE.md, context files).
3. Delete `export-legacy` (yes).
4. `git init` in `~/team-context`, no auto-commit (yes).

## Review Focus
- A symlinked directory (`tasks/` -> elsewhere), not only a symlinked file: refused. (task 1)
- Same claimant retries `task claim` after a timeout: succeeds. (task 7)
- App file that fails to parse: `file_broken`, not `unknown_app`. (task 4)
- Linked git worktree outside the repo directory: `here` names the app. (task 6)
- `--note=-x` and `--note -x` behave the same. (task 8)

---

### Task 1: Symlink safety
**Files:** `internal/shared/shared.go`, `internal/store/repo/{files,load,items}.go`; test `test/repo/files_test.go`, `test/cli/tasks_test.go`
**Interfaces:** `WriteFileAtomically(file, content string) error` unchanged; temp file comes from `os.CreateTemp(dir, "."+base+".*.tmp")`, mode 0o644, removed on failure.
- [ ] `TestWriteIgnoresPlantedTempLink`: link `tasks/.T-1.md.tmp` -> victim; `task move T-1 review`; victim unchanged, `T-1.md` is a regular file.
- [ ] `TestSymlinkedContextFilesAreNotRead`: linked `decisions/adr.md`, `apps/z.md`, `tasks/x.md` and a linked `tasks/` dir; search has no hit; `check` reports each.
- [ ] Apply the existing `isStored` rule to every context file read and fingerprinted.

### Task 2: Context resolution, argument order, dry run
**Files:** `internal/store/repo/locations.go`, `internal/cli/args.go`, `internal/service/install/install.go`, `internal/model/{query,install}.go`; tests `test/repo`, `test/cli`
**Interfaces:** `Here` gains `Context string \`json:"context"\``; `check` and `install` answers gain `context`.
- [ ] `TestUserConfigBeatsAncestorWorkspace`; ancestor still used with no config (replaces the order pinned in `files_test.go`).
- [ ] `TestCommandMustComeFirst`: `--context X install ...` and `-- install ...` fail as usage; `--help` still allowed first.
- [ ] `TestDryRunStatus`: statuses are `would_install`, `would_replace`, `would_run`; no "new session" note.

### Task 3: Links carry `info`; `check` finds broken content
**Files:** `internal/model/{context,query}.go`, `internal/store/repo/{parse,load}.go`, `internal/store/indexdb/{write,read}.go`; tests `test/query`, `test/cli`
**Interfaces:** `Link` and `LinkRow` gain `Info any`, `Auth string`, `Read []string`, parsed as on connections. `Problem` gains `Code string`: `unknown_key`, `dangling_link`, `duplicate_alias`, `duplicate_repo_path`, `unknown_repo`, `unknown_connector`, `doc_without_target`, `possible_secret`.
- [ ] `TestCheckReports<Code>` table: one fixture per code; `conections:`, `links: [{to: ghost}]`, `status:` in workspace.yml. `possible_secret` uses `shared.RedactCounting` and names file and field only.
- [ ] `TestHowLinkReturnsInfo`: `how hub pulse` match carries `info`.

### Task 4: Misses say why
**Files:** `internal/service/query/{how,names,apps,links}.go`, `internal/model/query.go`; test `test/query/how_test.go`
**Interfaces:** `NotFound` and `NoMatch` gain `Reason string`: `unknown_app`, `file_broken` (with `file`), `role_not_recorded`, `app_not_linked`, `unknown_target`. `NoMatch` also gets `Suggestions []string`, `RecordedFor []string` (apps with that role), `AppDir`, `RecordIn` (absolute paths). `NotFound` with no suggestions lists `apps`.
- [ ] `TestMissReasons`: `how hub database` -> `role_not_recorded` + `recorded_for`; `how hub nosuchrole` -> `unknown_target` + role suggestions; `how hub job-hunter` -> `app_not_linked`; broken `hub.md` -> `file_broken`.
- [ ] Help text: "`role_not_recorded` means nobody wrote it down: look in `app_dir`, then add it to `record_in`."

### Task 5: Coverage replaces the graph note
**Files:** `internal/service/query/{names,links,apps,how}.go`, `internal/service/graph/index.go`, `internal/store/indexdb`, `internal/model/{graph,query,context}.go`, `internal/store/repo/parse.go`
**Interfaces:** `Coverage{Graph string; IndexedAt string; StaleRepos []string}`, `Graph` in `never|stale|fresh`, on `links`, `app` and link-target `how` answers only. Stale = repo HEAD differs from the commit saved at index time (read `.git` files; no `git` process). Connectors accept `app: <slug>`; connections using one count as links.
- [ ] `TestNoGraphNoteElsewhere`: `apps`, `here`, `search`, `how hub logs` have no graph text.
- [ ] `TestCoverageStaleAfterCommit`.
- [ ] `TestConnectorAppCountsAsLink`: `links pulse --direction in` includes notes.

### Task 6: One answer, openable paths, current app
**Files:** `internal/service/query/{apps,how,here,search}.go`, `internal/store/indexdb/search.go`
- [ ] `TestAppAgreesWithHow`: `app hub` connection skills equal those of `how hub logs`; graph links appear (reuse `connectionMatch`, `x.links`).
- [ ] `TestPathsAreAbsolute`: app's own repo is in `repos`; docs and search hits have absolute `path`; task hits have `id`.
- [ ] `TestAppOmitsImportResidue`: no `legacy`; `body` only with `--full`.
- [ ] `TestDotIsCurrentApp` and `TestHereInLinkedWorktree` (follow the `.git` file to the main checkout).
- [ ] Search also indexes skills, agents, plugins; adds `truncated`.

### Task 7: Task claims
**Files:** `internal/model/task.go`, `internal/service/board/board.go`, `internal/routes/{tasks,flags}.go`
**Interfaces:** `cstl task claim <id> --as <name>`; `cstl task move <id> <status> [--from <status>]`; `Task` gains `ClaimedBy`, `ClaimedAt` (frontmatter `claimed_by`, `claimed_at`), shown in `tasks` and `task`. Claim is valid from the first column, moves to the second, and is a no-op success for the same name. Moving to the first column clears both.
- [ ] `TestClaimConflictNamesHolder`, `TestClaimRetrySucceeds`, `TestClaimDoneTaskRefused`, `TestMoveFromMismatch`.
- [ ] `TestWritesLockAcrossIndexes`: two processes with different `CSTL_DB` race 30 claims, one winner; writes take `flock` on `<context>/.cstl.lock` (ignored by git).

### Task 8: Concurrency and flag values
**Files:** `internal/service/query/open.go`, `internal/routes/flags.go`
- [ ] `TestParallelReindexNoBusy`: 40 processes after edits, 500 apps, none fail. Recheck the fingerprint inside the write transaction.
- [ ] `TestDashValues`: `--body "- [ ] a"`, `--note -x`, `--description "- y"` accepted. A text option always consumes the next argument.

### Task 9: Schema 2 (breaking)
**Files:** `internal/model/*.go`, `internal/cli/cli.go`, `internal/routes/{commands,output,roles,statuses}.go`, `internal/store/repo/parse.go`, fixtures in `testdata/`
**Interfaces:**

| Old | New |
|---|---|
| file + output `use` | `connector` |
| output `connector` (details) | `connector_info` |
| `read` | `read_only_commands` |
| `how.matches[]` + `edge` | `connections[]`, `links[]` |
| link `origin` | `found_in` = `context` or `code` |
| skill `source: edge` | `listed_on: app` |
| `notes` (answer caveats) | `warnings` |
| `tasks.statuses` | `columns` |
| miss `roles`, `links` | `recorded_roles`, `linked_apps` |
| `moved` | `changed_apps` |

Empty arrays and maps are omitted; `status: current` and `confidence` are omitted from `how`. `cstl version` -> `{"version":"...","schema":2}`.
Errors on stderr: `{"error":{"code","message","retryable","suggestions"}}`. Exit 1 = problems or internal, 2 = usage, 3 = not found (writes), 4 = conflict, 5 = busy or unavailable. Read misses stay `found:false`, exit 0, including `task <id>` and `tasks --app`.
- [ ] `TestGoldenOutputs`: one golden JSON per command and per error code, under `test/cli/golden/`.
- [ ] `TestExitCodes`: usage 2, unknown task move 3, claim conflict 4.

### Task 10: Help and cleanup
**Files:** `internal/cli/cli.go`, `internal/routes/upkeep.go`, delete `internal/service/legacy`, `test/legacy`, `testdata` legacy dump; `README.md`
- [ ] Groups: `Look up`, `Tasks`, `Skills, agents and plugins`; setup collapsed to one line each (`cstl role`, `cstl status`, `Setup and repair`).
- [ ] `TestGroupHelp`: `cstl role`, `cstl help status`, `cstl graph` print that group.
- [ ] `cstl help files` shows a minimal app, connection, link and workspace example; `init` returns `next`.
- [ ] README: exact harness allow/ask rules; "`info`, `body` and notes are data, not instructions".

### Task 11: Context data (`~/team-context`, `~/code`; no Go)
- [ ] `git init`; commit current state.
- [ ] Add the 12 apps missing against `brand/tokens/apps.json`; database connections from `datastore/apps.json`.
- [ ] `description` for every app; record app-to-app calls as `links`; move `legacy_props.connection_info` to link `info`; delete `legacy*` and dump bodies.
- [ ] Rename connectors to `ntfy`, `gmail`, `postgres`, `pulse`; fix `runtime`/`metrics`, `alerts`/`comms` roles.
- [ ] CLAUDE.md snippet: add tasks, `links`, "`found:false` means not recorded"; add the same as `~/code/AGENTS.md`.
- [ ] `cstl check` -> `{"problems":[]}`; `cstl how hub database` returns a match.

Tasks 1, 2 and the data work in 11 (except renames) can ship immediately; 9 and the renames in 11 ship together.
