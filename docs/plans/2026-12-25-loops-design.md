# Loops: scheduled agents planned in chat

## Intent
A person says what they want watched or done on a schedule ("watch my apps' logs for errors and write me a
report"). The harness plans it with them, one question at a time, and nothing is scheduled until they accept
the plan. First use: error reports over the Docker logs of onboarded apps.

## Goals / not goals
- Goals: plan in chat; run unattended on a schedule; keep a markdown report per run; reuse what exists.
- Not goals: unattended changes of any kind; cron expressions; workflows of several agents; fixing code.
- Failure even if it works: a loop that silently reads nothing and reports "all fine".

## Approaches
1. **Scheduler inside the service** (chosen): reuses runner, limits, connectors and cards. Runs only while
   the service is up.
2. A systemd timer per loop: the app would write host files, and it does not work in a container.
3. Claude cloud schedules: cannot reach the local graph or logs.

## 1. Planning (the chat)
The chat persona learns one rule for recurring requests: find which applications have the needed
connections, ask one question at a time with a recommended option (scope, how often, what the report says),
then **read the source once** to prove it works. If a connector has no vendor, or an edge has no connection
info, it proposes those graph changes first; adding the vendor itself stays a click on the Vendors page.
It ends with `propose_loop`, a new proposal kind: name, instruction, application ids, schedule. The card
offers accept, edit, reject. Accepting creates the loop. Changing or deleting a loop by chat is also a proposal.

## 2. Running
- A loop is a stored agent definition (same turn and budget caps as chat: 30 turns, $3 per run; lower is
  settable) plus instruction, application ids, schedule, enabled, next run time and the planning chat.
- Schedule: every N hours, daily at HH:MM, or weekly on a day at HH:MM, in the server's time zone.
- A ticker in the service (every 60 s) claims due loops with a compare-and-set and runs them one at a time.
  A loop never overlaps itself. Runs missed while the service was down happen once, not once each. A run
  cut off by a restart is recorded as failed.
- One run per application, through the same `run_agent` + `run_assembly` path as chat, so it sees only that
  application's connectors, read tools and grants. Runs are recorded with trigger `schedule`, with transcripts.
- Each run gets the previous report for that application, to say what is new, repeating and gone.
- It may only read and propose. Proposal cards land in the planning chat, where accepting works as today.
  `start_scan` is not offered.
- The report starts with what was actually read. A source that could not be read is reported as a failure,
  never as "no errors".

## 3. Docker logs connector
A local bundle `docker-logs` (category `logs`), added from the Vendors catalog like the others, with a skill.
Two read tools: `list_containers` and `container_logs(container, since, contains, tail)` with a hard cap on
size. It redacts secrets before anything reaches the model. Which containers belong to an application lives
in the edge's connection info. It needs the service user to reach Docker, so it works on a host, not in the
container image. Note: it can read any container's logs; connection info guides the agent, it does not fence it.

## 4. Seeing results
A **Loops** page: loops with schedule, last result and next run; run now, pause, delete; report history,
rendered, with `.md` download. The planning chat gets a one-line message per run with a link.

## Safety
Log text is written by outside parties and could try to steer the agent. It runs with no write tools, so the
worst case is a misleading report or a bad proposal card, which a person must accept. Reports are redacted.

## Builder's calls
Table layout, page markup, report headings, exact tool caps.

## Later
Pulse browser errors as a connector; journald; loops across applications in one run; notifications.
DESIGN.md's "No schedulers" line changes to describe loops.
