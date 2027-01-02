# Bundled agents and scheduled loops

## Intent
A user who installs cstl gets a working team of agents and a scheduled health report without writing prompts.
Both are offered during onboarding; nothing is installed or scheduled without a yes.

## User experience
1. Onboarding ends with one question: which agents (all five recommended; what each is for is shown) and whether to
   schedule the health loop for this app, how often. An agent the user already has under that name is left alone.
   A "no" is remembered in `~/.config/cstl/skip-setup`.
2. `/cstl:agents` and `/cstl:loop` do the same at any time. `/cstl:feature`, `/cstl:bugfix` and `/cstl:decide` are
   what make the agents useful: they run them in the right order with an approval stop.
3. Before scheduling, `--dry-run` shows the exact commands the unattended run may execute, the ones left out and the
   sources it will not see, so the user can record more `read_only_commands` first.
4. The report is a file whose first lines work as a notification; `--notify` pipes them to any command.

## Approaches to scheduling
| Approach | Trade-off |
|---|---|
| **cron (chosen)** | Runs with the terminal closed, Linux and macOS, any harness. Missed while the machine is off. |
| systemd user timers | Catches up missed runs; Linux only. |
| The harness's own loop | No setup; dies with the session, and differs per harness. |

## Decisions
- Agents and the health prompt are embedded in the binary. A file of the same name in the context repo
  (`agents/`, `loops/`) replaces the bundled one, so a team can change them.
- An unattended run gets read tools, read-only `cstl` commands and the app's recorded `read_only_commands`
  exactly as written (`<window>` is filled in). Dependencies add their runtime and alerts commands.
- Prompt and command list are copied at `schedule` time into the local state directory. A later change in the shared
  context repo changes nothing until the user schedules again; `cstl loops` marks it `outdated`.
- Commands that are not one command, hold `*`, an unfilled placeholder or a secret are never allowed.
- Loops run on `claude` and `omp`, as `install` does. Codex and pi get the agents-free skill only.

## Non-goals
Running loops on a server, acting on findings, writing to the context repo from a loop, per-command approval at run
time.

## Risks
- A recorded "read-only" command that changes something would run unattended: the dry run is the review.
- The user's own harness allow rules still apply to a scheduled run.
- Cron has no login environment: tokens go in `~/.config/cstl/loop.env`.
