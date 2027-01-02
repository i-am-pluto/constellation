# Agents and loops

The harness you are in is `claude` or `omp` below. `cstl install` and `cstl loop` work for those two only: in codex
or pi say so; `cstl loop show` still works.

## Agents

`cstl agents` lists what can be installed. The bundled ones:

| Agent | For | Writes |
|---|---|---|
| architect | explores and plans a complex feature or a design choice | nothing |
| investigator | traces a bug to its cause with evidence | nothing |
| implementer | carries out an approved plan or fix, with tests | code |
| tester | acceptance scenarios, regression tests, verification | tests only |
| reviewer | second opinion on risky changes (the most expensive model) | nothing |

1. For each one, `cstl install agent <name> --for <harness> --dry-run`: `would_install` is missing, `unchanged` is
   there already. A conflict error means the user has their own under that name: keep it, unless they say to replace
   it (`--force`).
2. Ask once, showing the table for the missing ones, which to install. Recommend all of them.
3. `cstl install agent <name> --for <harness>` for each chosen one. A new session sees them.
4. Say how to use them: `/cstl:feature`, `/cstl:bugfix`, `/cstl:decide`, or by naming an agent.

A team changes an agent for everyone with `agents/<name>.md` in the context repo.

## Loops

A loop is a prompt run again and again against one app. `cstl loops` lists them and where each is scheduled.
`health` reports what is failing and what is silently falling back, from logs, metrics, alerts, runtime, comms,
cost and dependencies.

**Run now, in this session:** `cstl loop show health --app <app>` prints the prompt; follow it.

**Schedule** (cron on this machine, runs with no agent open):

1. `cstl loop schedule health --app <app> --for <harness> --dry-run`.
2. Show the user, in plain words:
   - `allow`: the exact commands every run executes without asking. Anything that could change something: do not
     schedule; move it out of `read_only_commands`.
   - `skipped`: recorded but not usable, and why.
   - `blind`: health sources with nothing to read them. Offer to find the read-only command with the user, try it
     once, record it in `read_only_commands` (`<window>` stands for the time range, such as
     `kubectl logs deploy/orders --since=<window>`) and dry-run again. Bound logs by time, never by a line count
     (`--tail`, `head`, `--limit`): a run cannot widen it, so a busy app's report would cover only the last minutes.
3. Ask how often (default daily at 09:00: `--every 1d --at 09:00`; also `30m`, `6h`, `7d`), and where to send the
   summary. `--notify '<command>'` gets it on stdin, for example
   `--notify 'curl -sf -d @- https://ntfy.sh/<topic>'`. A token the command or a recorded command needs goes in
   `~/.config/cstl/loop.env` (`NAME=value` lines), because cron has no login environment. The user writes it; you
   never see the value.
4. After a yes, run it without `--dry-run`, then offer `cstl loop run health --app <app>` once to prove it works.
   Read the report and fix what it could not reach. Claude Code also refuses a command that reads a local file outside
   its working directory; `--for omp` does not.

Reports are in the `reports` directory the answer names; `latest.md` is the last one. `cstl loops` says `outdated`
when the context changed since scheduling: dry-run again and reschedule. `cstl loop unschedule health --app <app>`
stops it. Runs are missed while the machine is off.

A team adds its own loop as `loops/<name>.md` in the context repo (`cstl help files`).
