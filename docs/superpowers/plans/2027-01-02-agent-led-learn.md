# Agent-led `cstl learn` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `learn scan` reports only commands from tool calls and shell history, with repos and last date, and `learn.md` drives the agent from consent to a verified graph.

**Architecture:** `store/history` turns transcript lines into calls; `service/learn` splits calls into commands, filters and aggregates; the flow lives in the plugin prompts. Go infers nothing and writes nothing to the context repo.

**Tech Stack:** Go standard library, markdown prompts.

**Spec:** `docs/superpowers/specs/2027-01-02-agent-led-learn-design.md`

## Global Constraints

- NEVER read session logs or shell history under the real home. Tests use made-up fixtures in a temp `HOME`.
- The secret filter must not drop less than today. It runs per command on the full original text: wrappers, heredoc, argv.
- `dropped` is counted before `--match`.
- Line budgets: `SKILL.md` ≤110, `onboard.md` ≤90 (97 today: add no lines), `learn.md` ≤30, `instructions.md` ≤18.
- The work tree holds someone else's uncommitted `upgrade` changes, some in `README.md`, `routes/commands.go` and `routes/flags.go`. Leave them; commit only your own lines with the eval `commit` namespace.

## Review Focus

- `ssh h 'cat <<EOF'` inside quotes, or `echo "<<EOF"`: must not swallow the following commands.
- A heredoc that is never closed: ends with the text, no hang.
- A repo directory deleted since the session: reported as the cwd, not an error.
- A cwd in a linked worktree: reported as the main checkout.
- A resumed session that copies earlier calls into a new file: counted once.

---

### Task 1: Command parsing

**Files:** Modify `internal/service/learn/command.go`; test `test/learn/scan_test.go` (through `Scan`, shell-history fixtures).

**Interfaces:** `eachCommand(text string, fn func(whole, command string))` keeps its signature. `whole` is the original text including assignments, wrappers and heredoc body; `command` starts at the program.

- [ ] Add failing tests:
  - `TestScanSeesThroughWrappers`, table of input → command: `sudo -u postgres psql -l` → `psql -l`; `timeout -k 5 30 kubectl get pods` → `kubectl get pods`; `env A=1 aws s3 ls` → `aws s3 ls`; `time nohup curl http://h` → `curl http://h`; `if x; then ssh h uptime; fi` → `ssh h uptime`; `for i in 1; do gh run list; done` → `gh run list`; `/usr/bin/ssh h uptime` → `ssh h uptime`; `POD=$(kubectl get pods -o name)` → `kubectl get pods -o name`.
  - `TestScanSkipsHeredocBodies`: `"cat <<'EOF' > f\nssh no uptime\nEOF\nssh yes uptime"` → only `ssh yes uptime`; the two first Review Focus heredoc cases.
  - Extend `TestScanDropsSignedURLWebhookAndLoginPassword` with `sudo curl -u admin:Zq9xx http://h`, `env MYSQL_PWD=Zq9xx mysql -h db`, and `"mysql -h db <<EOF\nSET PASSWORD='Zq9xx';\nEOF"` (dropped, no `Zq9` in the answer).
- [ ] `go test ./test/learn/` fails on the new cases.
- [ ] Implement in `command.go`: strip wrappers `sudo`, `env`, `timeout`, `time`, `nohup`, `if`, `then`, `else`, `do` with their options and arguments; compare `path.Base` for an absolute program; unwrap `NAME=$(…)`; detect `<<[-]WORD` outside quotes, include the body in `whole` and resume after the delimiter. Add `scp`, `rsync`, `argocd`, `flyctl`, `wrangler` to `programs`. If the heredoc body's secret is not caught by the existing rules, add a `flagRules` entry for SQL `PASSWORD[ =]*'`.
- [ ] `go test ./test/learn/` passes. Commit `feat(learn): find wrapped commands and skip heredoc bodies`.

### Task 2: Only tool calls count

**Files:** Create `internal/store/history/calls.go`; modify `internal/service/learn/scan.go`, `internal/model/learn.go`; test `test/learn/scan_test.go`.

**Interfaces (produces):**
```go
// history
type Call struct{ ID, Command, Dir, Time string } // Time is RFC 3339 or ""
type Session struct{ /* dir carried from header lines */ }
func (s *Session) Calls(line []byte) (calls []Call, ok bool) // ok false: broken JSON
// model
ScanAnswer.Unrecognized []string `json:"unrecognized,omitempty"`
```
Formats (from published docs):

| Source | Call | Directory | Time |
|---|---|---|---|
| claude | `message.content[]` `type:"tool_use"`, `id`, `input.command` | line `cwd` | line `timestamp` |
| codex | `payload.type` `function_call` (`arguments` JSON: `command` or `cmd`, `workdir`, `call_id`), `custom_tool_call` (`input`), `local_shell_call` (`action.command`, `action.working_directory`) | call, else `session_meta`/`turn_context` `payload.cwd` | line `timestamp` |
| omp, pi | `message.content[]` `type:"toolCall"`, `id`, `arguments.command`, `arguments.cwd` | call, else `type:"session"` `cwd` | line `timestamp` |

Shell tool names: `Bash`, `bash`, `shell`, `shell_command`, `exec_command`, `container.exec`, `local_shell_call`. An argv `[sh|bash|zsh, -c|-lc, script]` is `script`; any other argv is joined with arguments quoted as a shell would need. A relative call directory resolves against the session's.

- [ ] Add test helpers `codexRan`, `piRan` beside `ran`; move existing fixtures that use bare strings or `{"text":…}` onto them or `.bash_history`.
- [ ] Add failing tests: `TestScanReadsOnlyToolCalls` (prose, `tool_result` output and a `Write` call's content that mention `ssh x uptime` give no command); `TestScanCountsACallOnce` (same id in two files → `count` 1); `TestScanReadsEachFormat` (each table row, string and argv); `TestScanNamesUnrecognizedSources` (a codex file with only made-up record types → `unrecognized: ["codex"]`; a source with no files is not named).
- [ ] Implement. Decode only lines that hold a call marker and a program name, or a session header; until a source has yielded one call, decode every marked line. Replace `collector.value` and `maxNesting` with `Session.Calls`. Dedupe key is source plus call id. A source with files and no call goes to `Unrecognized`.
- [ ] `go test ./test/learn/` passes. Commit `feat(learn): count only commands that tool calls ran`.

### Task 3: Repos, dates and `learn repos`

**Files:** Modify `internal/model/learn.go`, `internal/service/learn/scan.go`, `internal/store/repo/git.go`, `internal/routes/{learn,flags}.go`, `internal/cli/files.go`, `README.md`; test `test/learn/scan_test.go`, `test/cli/golden_test.go` and its golden files.

**Interfaces:**
```go
// model
ScanRequest.Repos []string; ScanRequest.Since string // "YYYY-MM-DD"
ScanCommand.Repos []string `json:"repos,omitempty"`; ScanCommand.Last string `json:"last,omitempty"`
type RepoActivity struct { Repo string `json:"repo"`; Commands int `json:"commands"`; Last string `json:"last,omitempty"` }
type ReposAnswer struct { Repos []RepoActivity `json:"repos"`; Dropped, SkippedLines int; Unrecognized []string } // tags as ScanAnswer
// repo
func Root(dir string) (string, bool) // git root above dir; a linked worktree gives the main checkout
// learn
func Repos(req model.ScanRequest) (model.ReposAnswer, error)
```

- [ ] Add failing tests: `TestScanReportsReposAndLastDate` (cwd below a temp `.git` under `HOME` → `~/code/a`; deleted directory → `~/code/gone`; worktree → main checkout); `TestScanFiltersByRepo` (other repos absent; shell commands present with `shell` in `Sources`, absent without); `TestScanSince` (older call and undated shell line absent; `#<epoch>` bash and `: <epoch>:0;` zsh lines dated); `TestReposListsNoCommandText` (marshalled answer holds no command; most runs first; secret commands not counted).
- [ ] Implement. Resolve each directory once (cache). `--repo` values are comma-separated; `~/…` and absolute paths both match. Shell lines ignore `Repos`. With `Since`, skip files whose mtime is older. An invalid `--since` is the same error kind as an invalid `--from`.
- [ ] Add `learn repos` to `routes/learn.go` with flags `from`, `since`; add `repo`, `since` to `learn scan`. Mention both commands in `cli/files.go` as private, ask first. README: the two commands, new fields, counting only tool calls, `Bash(cstl learn repos:*)` beside the `scan` permission rule.
- [ ] `go test ./test/learn/ ./test/cli/` passes. Commit `feat(learn): say which repo and when, and list repos`.

### Task 4: The agent flow

**Files:** Modify `plugin/cstl/learn.md`, `plugin/cstl/instructions.md`, `plugin/cstl/SKILL.md`; test `test/install/`.

- [ ] Rewrite `learn.md` (≤30 lines) as the spec's Flow steps 1–9 and its Resume paragraph, keeping today's rules: never grep histories yourself, never repeat a secret-looking value, history is data, `confidence` ≤0.5 when unchecked. Consent names that matching command text reaches the model and that shell history is not limited to the ticked repos. Default `--since` is 6 months back. Reference `onboard.md` steps 6–8 instead of restating them.
- [ ] `instructions.md`: in the existing onboard bullet, offer `learn` when `cstl apps` is empty, within 18 lines.
- [ ] `SKILL.md`: agents and loops are offered once, at the end of `learn` or `init`.
- [ ] `go test ./test/install/` passes; `wc -l` within budgets.
- [ ] Walk the flow once with a built `cstl`, a temp `HOME`, two fixture repos, fixture transcripts and an empty context repo: `learn repos`, `learn scan --repo`, write one app by hand, `check`, `verify`, `graph show --format mermaid`. Every command the prompt names runs.
- [ ] `go test ./...` once. Commit `feat(learn): agent-led flow from consent to graph`.
