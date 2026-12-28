# Command line (no browser)

`dev/cs.py` does from a shell what the UI does against a running app. Python 3 standard library only.

```
python3 dev/cs.py [--url URL] [--json] COMMAND ...
```

Base URL: `--url`, else `$CONSTELLATION_URL`, else `http://127.0.0.1:8100` (the container default; a
`dev/serve.sh` install listens on 7811). Default output is compact text; `--json` prints full JSON. Text from models or repos is passed through the repo scrub rules before printing.

Exit codes: 0 ok, 1 failure, 2 usage, 3 waiting for the user (a question needs an answer).

| command | what it does |
|---|---|
| `health` | app up, migrations applied (edge-type registry readable), model access (read from the latest layer-2 outcome: ok, missing, failing, unknown; there is no model endpoint) |
| `start NAME PATH [--private-source X]` | POST /api/sessions, prints job id |
| `watch JOB [--after N] [--until-wait] [--timeout S]` | one line per event (seq, type, summary); exit 3 at an open question with `--until-wait`, or on timeout while waiting |
| `status JOB` | state, layers with counts and error codes, open questions; exit 3 if waiting, 1 if failed |
| `questions [--job J \| --app A] [--status open]` | id, kind, text, proposed value |
| `answer QID accept\|reject\|edit [--value JSON]` or `answer QID --text TEXT` | `ask:` ids go through the sessions answer route, all others through the questions route |
| `resume JOB` | resume an interrupted session |
| `graph APP [--depth N]` | outline: nodes by type with confidence, source, `locked`, `LOW`; edges as `a -[type]-> b` |
| `gaps APP [--depth N]` | what **Show gaps** lists: nodes with open questions or low confidence (count = `Gaps (N)`), plus low-confidence edges, with node ids and question ids; prints elapsed seconds |
| `fix-gap QID accept\|reject\|edit [--value JSON]` | answers, re-reads the node or edge, prints confidence before and after and whether the gap total dropped (exit 1 if it did not); prints elapsed seconds |
| `transcript RUN_ID`, `job-transcript JOB` | scrubbed agent transcript rows |
| `verify APP [PATH] [--auto-accept]` | smoke: start (default path `/repos/constellation/fixtures/sample-app`), watch, print any question, layers, then gaps; exit 3 if a question is waiting |

`APP` is a name (`sample-app`) or an id (`application:sample-app`).

`--auto-accept` (verify only) accepts `confirm_fact` questions so an unattended run completes. Each such answer is printed with a `AUTO-ACCEPT (unattended ...)` label: it writes a locked user fact that no human reviewed, so use it on throwaway data only.

Gap flow, browserless:

```
dev/cs.py gaps application:sample-app           # find a gap: note the question id
dev/cs.py fix-gap confirm:logs_in:...>... accept # answer it; prints before/after and "dropped: yes"
```

Tests: `python -m pytest tests/cli -rs` (needs a Postgres, `E2E_TEST_DATABASE_URL`).
