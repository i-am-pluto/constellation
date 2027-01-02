# Agent-led `cstl learn`

## Why
`learn` should build a useful graph from past work. Today the agent gets command text, a count and a harness name:
no repo or date, prose counts as a run, wrapped and argv-form commands are lost, and `learn.md` has no repo choice,
no code graph, no done step and no resume.

## Goals
- Every command from a session is one that a tool call ran or tried, with its repos and last date.
- The user picks repos and a period before the model sees any command.
- One agent flow from consent to a verified graph the user has seen, resumable after an interruption.

## Non-goals and anti-goals
- No LLM, inference or context-repo writes in Go. No proposal store, no `accept`/`apply`.
- No success or exit status from transcripts: `cstl verify run` is the proof that a command works.
- The secret filter must not drop less than today.
- Nothing is written to the context repo without the user accepting it.

## Approaches
1. **Agent orchestrates, Go supplies facts (chosen).** Costs one parser per transcript format.
2. Prompt only: cheapest; repo attribution stays guesswork.
3. Go proposal store with `accept`/`apply`: enforces acceptance and resume; new schema and second write path.

## Go changes

### Reading
- Sessions: only the command argument of shell tool calls, once per call id. Prose, tool output and file contents are
  ignored. Shell history is read as today.
- Each format yields `(command, cwd, time)`. Claude: `tool_use` blocks, `cwd`, `timestamp`. Codex: function and
  custom tool calls, `session_meta` cwd. omp and pi: `toolCall` blocks, session header cwd. The argument is a string
  or an argv array; `bash -lc <script>` means the script. A call's own working directory wins over the session's.
- These shapes come from published docs, not from the user's logs. Fixtures are made up. A source whose files yield no
  tool call at all is named in `unrecognized`, so a format change is not read as "no history".

### Parsing
- Found behind `sudo`, `env`, `timeout`, `time`, `nohup`, `then`, `do`, an absolute path, and inside `VAR=$(…)`. The
  reported command starts at the program.
- Heredoc bodies are not commands.
- The secret check runs per command, as today, on its full original text: wrappers, its heredoc and argv included.
- A denied or failed call still counts: results are not matched to calls. `verify run` catches bad commands.
- Add `scp`, `rsync`, `argocd`, `flyctl`, `wrangler`.

### Commands
- `cstl learn repos [--from …] [--since YYYY-MM-DD]`: the repos that have matching commands, with counts and last date.
  No command text.
- `cstl learn scan … [--repo <path,…>] [--since YYYY-MM-DD]`: each command also has `repos` and `last`.
- A repo is the git root above the cwd, written `~/…`; the cwd itself when there is none or it is gone.
- Session commands outside the ticked repos are not shown. Shell history has no repo, so `--repo` does not filter it:
  it is read only when `shell` is in `--from`, and consent says it is not limited to the ticked repos.
- `--since` leaves out undated shell lines.

## Flow (`plugin/cstl/learn.md`, same for all harnesses)
1. Consent: which sources, and that matching command text reaches the model.
2. `learn repos`; the user ticks repos. Default period 6 months.
3. Register the ticked repos in `workspace.yml` with minimal apps, after approval; `cstl graph index` when available.
4. `learn scan --repo … --since …`. One read-only worker per repo where the harness has subagents, else in turn. Git
   log and docs only if approved.
5. Merge: compare with `cstl app`, `cstl search`, `cstl graph show`. Code links come from the graph; history adds
   connections (hosts, clusters, databases, logs).
6. One review per app, disputes and low confidence first.
7. Write accepted entries as in `onboard.md` step 6, `cstl check`, commit.
8. Run approved commands as in `onboard.md` step 7.
9. Done as in `onboard.md` step 8, showing the Mermaid graph and remaining gaps.

Resume: the agent keeps one progress file per context repo under `~/.local/state/cstl/learn/` with the chosen scope,
the step reached and, per app, accepted, rejected and unknown items. No command text or history. An interrupted run
continues from it. A run after a finished one asks for consent and scope again, and does not re-propose rejected items.

Also: the standing instructions offer `learn` when `cstl apps` is empty; agents and loops are offered once, at the end.
README documents the two commands and the changed counting. `learn repos` is a permission-ask command like
`learn scan`.

## Checks
`go test ./test/learn/`: each format's tool call; prose and tool output ignored; a repeated call id counted once; each
wrapper; heredoc; secrets inside a wrapper, heredoc and argv still dropped; `--repo` with and without `shell`,
`--since`, undated shell lines; `unrecognized`. The flow is walked once on a synthetic home and workspace.

## Left to the builder
Package layout of the parsers, JSON field names beyond those above, prompt wording.
