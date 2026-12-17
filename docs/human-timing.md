# Gap-fix timing (to be done once, by a human)

Goal (Done-means 4): a person finds a gap on the graph and fixes it in under one minute. Nobody has timed this; the agent that wrote this sheet did not time it. Use a stopwatch.

## Before you start (not timed)
1. App running: `docker compose up -d --build` (http://127.0.0.1:8100). Use a fresh person who has not seen the graph page if you can.
2. Make sure there is a gap: open **Onboard**, name `sample-app`, path `/repos/constellation/fixtures/sample-app`, **Start**. Wait until the status is `completed` or `partial` (without model credentials it ends `partial`; the scanners still leave gap questions such as "no logs connector").
3. Open http://127.0.0.1:8100/ in a blank tab and stop. Do not open the Graph page yet.

## Timed run
Start the stopwatch when the person is told: "Find something missing on the graph and fix it."

| # | Step | What counts as done |
|---|---|---|
| 1 | Click **Graph** in the top nav | graph canvas visible |
| 2 | Tick **Show gaps** | an amber ring and a count in brackets appear on a node, and "Gaps (N)" lists it |
| 3 | Click the amber node (or its entry in the Gaps list) | the question for that gap is shown in the side panel |
| 4 | Answer it: **Accept** the suggested fact (or Edit then save, if no suggestion fits) | panel confirms; the new edge is drawn |
| 5 | Stop the stopwatch when the gap count for that node drops by one or the edge is visible | |

Pass: total under 60 seconds with no help. Anything the person asked about or hesitated on goes in Notes.

## Results (write seconds)

| Run | Person (first name) | Step 1 | Step 2 | Step 3 | Step 4 | Total | Pass (<60) | Notes |
|---|---|---|---|---|---|---|---|---|
| 1 | | | | | | | | |
| 2 | | | | | | | | |
| 3 | | | | | | | | |

## After
- Check the fix stuck: on **Applications**, open the application and rescan (Onboard again with the same path); the accepted edge must still be there with confidence 1.0.
- Hand this table back so `docs/done-check.md` item 4 can be set to PASS or FAIL.

## Browserless equivalent (agents, CI, a terminal)
`dev/cs.py` (see `docs/cli.md`) runs the same flow without a browser, and `tests/cli/test_cs.py` runs it against the real app: `gaps APP` is step 2 (what Show gaps lists, with ids), `fix-gap QUESTION_ID accept` is steps 3 and 4, and its "gaps ... -> ... dropped: yes" line is step 5. Both print elapsed seconds. This proves the data path and the answer path work; it does not replace the human timing run, which measures finding and clicking.
