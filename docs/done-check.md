# Done check

Evidence that Constellation works end to end. Each row says how it was checked and when.
The previous log (from the first, company-internal build) was retired when Constellation became standalone;
the checks below are re-run against the standalone build.

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Full test suite passes | done 2026-12-18 | `dev/run-tests.sh -q` (unit, API, e2e and Playwright browser tests) |
| 2 | Chat in claude-code mode answers, streams and proposes | done 2026-12-18 | live run below: `start_scan`, graph tools, `show_in_graph` through the host's `claude` login |
| 3 | Family apps onboarded and questions answered | done 2026-12-18 | acceptance run below |
| 4 | Live journey (claude-code, `fixtures/sample-app`): scan from chat, "who owns sample-app?" names `team-sample` from CODEOWNERS, reply streams | done 2026-12-18 | `CONSTELLATION_LIVE=1 dev/run-tests.sh tests/e2e/test_live_journey.py` → 1 passed in 39s |
| 5 | Container image builds, runs as uid 10001, health check healthy, bundled `claude` CLI runs | done 2026-12-18 | `docker compose --profile container build app`; `docker run` → healthy, `claude --version` 2.1.352 |
| 6 | claude-code mode inside the container with a mounted Claude config | not verified | see `docs/model-access.md` |

## Acceptance run (2026-12-18)

The test the owner set: onboard five self-hosted apps from chat, then ask what Constellation can tell about
them. The server ran as a host process (`dev/serve.sh`, claude-code harness) behind `tailscale serve`. Personal
and host names are replaced with `<owner>` and `<host>` below.

### Onboarding, from one chat

"Scan /…/pulse", then "Now scan these four too: hub, tijori, job-notifier (name job-hunter) and notes". The chat
agent called `start_scan` once per repository; each job ran its three layers in the background.

| App | Layer 1 (scanners) | Layer 2 (agent) | Layer 3 (questions) | Agent cost |
|---|---|---|---|---|
| pulse | succeeded (7 nodes, 5,097 code facts) | succeeded, 4 nodes + 4 edges, 23 turns | 6 questions | $0.31 |
| hub | succeeded | succeeded, 8 model edges | succeeded | $0.19 |
| tijori | succeeded | succeeded, 9 model edges | succeeded | $0.35 |
| job-hunter | succeeded | succeeded, 5 model edges | succeeded | $0.38 |
| notes | succeeded | succeeded, 8 model edges | succeeded | $0.27 |

### The questions, answered in chat

**"What does pulse depend on?"** No `depends_on` to other applications. It named three model-inferred,
unconfirmed infrastructure links: data in the Postgres datastore on `prep-net` (0.75, from AGENTS.md), logs on
the Docker host (0.75, compose.yml), observed in the tailnet (0.7). It added that notes and tijori share that
datastore, that hub depends on pulse (0.8), and asked whether pulse collects data from the other apps.

**"Who or what owns tijori?"** The graph says `<owner>` at 0.6, model-inferred from compose.yml only. The agent
called this weak ("running on someone's laptop doesn't make them the owner") and asked who the owner is.

**"Which apps share the Postgres server?"** notes (0.8), tijori (0.8) and pulse (0.75), all on the one
`datastore` connector. It said no Postgres link is recorded for hub or job-hunter, and asked whether the apps
have separate databases.

**"Where are tijori's docs?"** In its repository: `CLAUDE.md` (scanner, 0.95), summarised by a model-written
"tijori purpose" document (0.85). No external docs tool is linked. It noticed the repository also holds
`tijori-browser`, and asked whether docs live anywhere outside the repo.

### What this shows, and the gaps it found

- Chat → claude-code → Constellation's MCP tools → graph works on a real machine, with streaming and focus.
- The agent separates scanner facts from model guesses and asks a person instead of asserting.
- Gap: hub and job-hunter also use the shared Postgres server, but their repositories never say so in a way the
  agent picked up (they use a vendored client, no `pg` dependency), so the graph misses them. Confirming one
  question per app, or a connection-info note on the datastore edge, closes it.
- Gap: ownership is weak everywhere. None of these repositories has CODEOWNERS or an owner line, so owners come
  from questions, not scans.
