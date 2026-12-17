# T112 Visual QA review

Viewport 1366x768, Chromium via `dev/ui/shots.py`. Screenshots: `final-empty/`, `final-seeded/` (12 pages x 2 modes; pages.json has 12 entries, not 10), `journey/` (main journey), `states/` (forced error and delayed loading). All 24 mode screenshots and 18 of the journey/state shots were opened with the Read tool (not individually opened: `journey/1,2,5a?,6b,7,8`, and `states/*` for apps, connectors, board error, jobs/onboard loading variants other than those listed in the table).
Method notes: error states were forced with Playwright route interception (HTTP 500 for `/api/**` and `/fragments/**`), loading states by delaying those routes 2.5 s. The DB was not stopped. Journey used the `StubRuntime` from `tests/ui_visual/test_workspace_flow.py` (no model calls).
Manifest: no 5xx. Empty mode: `app-detail`, `job-finished`, `job-waiting` return 404 (expected, nothing seeded; see D-01/D-02). No console errors in seeded mode. Seeded manifest console clean.

Severity: P0 broken, P1 confusing or ugly enough to block use, P2 polish.

## Per page verdicts

| Screenshot | What I see | Verdict |
|---|---|---|
| onboard__empty | Start form row plus two empty-state panels (No session open / The graph appears here). | usable with defects (D-10, D-11) |
| onboard-session-finished__empty | Same form, left panel shows red "Could not open the session" error state; console 404. | usable (error state good) |
| onboard-session-waiting__empty | Identical to the previous one. | usable |
| apps__empty | Applications heading, "Onboard an application" button, empty state with next step. | usable (D-12 wording) |
| app-detail__empty | Raw JSON `{"detail":"application ... not found"}` on a white page, no nav. | unusable (D-01) |
| graph__empty | Toolbar, empty state "Nothing here yet. Onboard an application." with link, side panel and legend. | usable with defects (D-20) |
| graph-root__empty | Red error state plus raw `GET 404: {"detail":...}` text in toolbar. | usable with defects (D-21) |
| questions__empty | Heading with 0 badge, filters, empty state saying what to do. | usable |
| board__empty | Empty state box above nine empty column headers; board is wider than the heading. | usable with defects (D-30, D-31) |
| connectors__empty | Category tables with verified/unverified chips, amber callout. | usable with defects (D-40) |
| job-finished__empty | Styled "Job not found" error state with back link. | usable |
| job-waiting__empty | Same. | usable |
| onboard__seeded | Same as empty (no session). | usable with defects (D-10, D-11) |
| onboard-session-finished__seeded | Chat on left (accepted confirm card greyed, unanswered free-text card disabled), graph on right. | usable with defects (D-12, D-13, D-14) |
| onboard-session-waiting__seeded | Interrupted session with a live Accept/Reject/Edit card and Resume button, graph right. | usable with defects (D-15) |
| apps__seeded | One-row table: avg confidence, amber low-confidence pill, gap, last verified. | usable |
| app-detail__seeded | Header, latest session chip, gap callout, Repository/Owner/Deployments/Connectors tables. | usable with defects (D-16, D-17) |
| graph__seeded | Cytoscape graph with edge labels, side panel. | usable with defects (D-22, D-23, D-24) |
| graph-root__seeded | Rooted graph, same panel. | usable with defects (D-22, D-23) |
| questions__seeded | 8 open questions grouped by subject; 4 gap cards show a permanent Node id/Props form; page is 2200 px tall. | usable with defects (D-32 to D-35) |
| board__seeded | Todo column with two task cards, 8 empty columns. | usable with defects (D-30 to D-33) |
| connectors__seeded | Same as empty with application count 1 on opensearch. | usable with defects (D-40) |
| job-finished__seeded | Header chip, Layers, Timeline, Transcript empty state. | usable with defects (D-50, D-51) |
| job-waiting__seeded | Interrupted job with Resume, layer2 shows `running`. | usable with defects (D-50, D-52) |

## Three states

| Page family | Empty | Error | Loading |
|---|---|---|---|
| onboard / workspace | seen (good) | seen (session not found, good). Forced 500 on `/api/**` for the form page itself captured (`states/onboard__error.png`): page looked identical to empty, no error shown (D-17b). | `states/onboard__loading.png` identical to empty; no loading state while repo list loads (D-17b) |
| apps (list, detail) | list good; detail raw JSON | server-rendered, no API call at load so interception had no effect; error only for 404/500 of the page itself (D-01) | not applicable (server-rendered); not shown |
| graph | good | good for 404 and 500 (red state) but raw text in toolbar and empty edge-type select (D-21) | seen, spinner state present (`states/graph__loading.png`) |
| questions | good | `states/questions__error.png` shows the **empty** state, not an error: a failed fragment load is reported as "No open questions" (D-36, P1) | `questions__loading.png` shows the empty state; the `#q-loading` indicator is hidden (D-37) |
| board | good | `states/board__error.png` looks like empty (D-36) | `board__loading.png` shows nothing loading (D-37) |
| connectors | good | server-rendered; not forceable | none |
| jobs | good | transcript fragment failure: `states/jobs-detail__error.png` shows "Loading transcript" spinner forever (D-53, P1) | seen, good |

Answer-step states: `/graph` answer-step (node question card Accept/Reject/Edit), `/board` approve/reject buttons and `/questions` Accept/Edit/Save edit **were never screenshotted after being clicked** (seeded runner only does GETs). Only the onboard answer step is covered (journey/3, journey/4).

## Main journey (journey/)

| Step | Result |
|---|---|
| Start session (`journey/1`, `2`) | ok |
| Question card (`journey/3-question-card.png`) | ok: card with proposed JSON, Accept/Reject/Edit, left chat, graph right |
| Answer (Accept) | ok; card greys out, user bubble "accept" appears |
| Graph updates (`journey/4-answered-graph-updated.png`) | ok: new `team-pay` node and edge appear (amber ring because it was written at 0.5 confidence, still amber after the user accepted; D-18) |
| Job page (`journey/5-job-page.png`) | defects: Layers table says all three layers `pending` although timeline shows layer1 and layer3 succeeded and job completed (D-50, P1) |
| Questions page (`journey/6-questions-all.png`) | ok: shows the answered question; heading badge says 0 while 1 row shown with status=all (D-38) |
| Jobs list `/jobs` (`journey/5a-jobs-list.png`) | exists and works but is reachable only from the "← Jobs" link; no nav entry (D-60) |
| Show gaps (`journey/7b-graph-show-gaps.png`) | works; legend gets clipped (D-24) |

No console or page errors during the journey.

## Defects

### P1
- **D-01 app-detail 404 is raw JSON** (`/apps/{id}` for a missing app): FastAPI JSON, no nav, no `.state` error. Needs a styled error page with a link back.
- **D-36 questions and board swallow fetch failures as the empty state.** A failed load shows "No open questions"/"No tasks yet", which tells the user the graph is fine. Needs the shared error state with a retry hint.
- **D-50 Job page Layers table does not reflect events.** Journey job: all layers `pending` though events show layer1 and layer3 succeeded. Seeded finished job: Counts and Message columns are `-` while the timeline shows `edges=14, nodes=12`.
- **D-53 Transcript fragment failure leaves "Loading transcript" spinner forever** (500 on `/fragments/jobs/{id}/transcript`). Needs the error state with retry.
- **D-15 Interrupted session still shows live Accept/Reject/Edit** (`onboard-session-waiting__seeded`). Answering while interrupted is confusing; either disable until Resume or say what happens.
- **D-32 Questions page, gap cards show a permanent edit form** (Node id, Props JSON, Save edit) on every gap question, making the page 2200 px; Accept is missing for gaps, and the "Edit" button above duplicates the always-open form.
- **D-35 Gap questions show `0.00 low` badge** (scanner gaps have no confidence); reads as "model is 0% sure". Show no confidence badge for gaps.
- **D-25 Application node gap count wrong (confirmed in code, not captured on screenshot).** `graph.js` `showQuestions()` calls `/api/questions?group=<node id>`, a prefix match, so the application node lists every child question (6 in the seed). Gap count and the question list for `application:*` therefore include child groups.
- **D-60 No Jobs entry in the top nav** (`base.html`; `/jobs` list exists and works). Only reachable via app detail session link.
- **D-61 `/jobs` has no entry in `dev/ui/pages.json`**, so the list was never screenshotted by the runner (I captured it manually in `journey/5a-jobs-list.png`). Task file restricts me to `docs/ui-review/**`, so not added; T113 to add.
- **D-17b Onboard page has no loading or API-error state for the initial repo list**: forced 500 and delayed run look identical to the empty page.

### P2
- **D-02 Console 404 noise** in empty mode for unknown sessions (expected, but session fetch 404 is logged as a console error).
- **D-10 Onboard form row misaligned**: "PRIVATE SOURCES (OPT IN)" label baseline sits lower than other labels; both inputs have the same placeholder `payments-api` (second should be a folder hint).
- **D-11 Raw status words** in the workspace chip: `waiting_for_user`; three unlabeled dots next to it (layer progress) have no legend or tooltip text visible.
- **D-12 Apps empty text**: "Use Onboard an application to add one." reads awkwardly (button label inlined into a sentence).
- **D-13 Finished session shows a disabled, empty free-text card** ("Which channel should alerts go to?" with disabled Send) with no explanation; answered vs unanswered is only a grey-out.
- **D-14 Same label for different nodes**: three nodes named `sample-app` (application, repository, deployment-ish) in workspace and graph with no type hint on the label.
- **D-16 Raw Python dict repr** in app-detail Scope column (`labels={'app': 'sample-api'}`); `Last verified` wraps to two lines in the Deployments table (column too narrow).
- **D-18 Amber (low-confidence) ring remains on a node the user just accepted** (`journey/4`): node was created at 0.5 confidence, status after accept not reflected in the graph pane.
- **D-20 Graph empty state link sits outside the state box** and is small and low contrast relative to the box.
- **D-21 Graph error shows raw `GET 404: {"detail":...}`** under the toolbar; the edge-type select goes blank on 500.
- **D-22 Graph labels overlap**: long task labels ("Add readiness probe to the sample deployment") collide with neighbour node labels; edge labels collide near nodes. Workspace pane truncates labels with an ellipsis but the graph page does not.
- **D-23 Graph canvas does not fill its container**: a pale vertical strip about 8 px wide at the right edge of the canvas (`graph__seeded`, x about 1001).
- **D-24 Side panel clipped**: with Show gaps on, the Legend loses its last item ("document") because the panel does not scroll or grow.
- **D-30 Board heading and board have different left edges** (heading in the 1200 px container at x=99, columns at x=12). Done via `main:has()` workaround for `main.wide`; fragile and misaligned.
- **D-31 Board column titles are title-cased from status keys**: "Mr Raised", "Uat", "Prod" (should be MR raised / UAT / Prod).
- **D-33 Board card buttons** are labelled by target status in lowercase ("approved", "rejected") and wrap onto two rows in a 128 px column; the Todo column is only 128 px wide so titles wrap to 4 lines.
- **D-34 Board empty state is stacked above the empty columns** (both the empty-state and nine zero columns), duplicate message.
- **D-37 htmx indicators hidden or zero height** (`#board-loading`, `#q-loading`, `height: 0` inline), so no loading feedback appears on board/questions filter changes.
- **D-38 Questions count badge** in heading counts open only (0 with status=all and one row).
- **D-40 Connectors page**: Notes column is dense multi-line prose with internal task ids ("unverified until T114", "human decision") in user-facing text; "Applications" count right-aligned far from its label; Refresh button gives no feedback.
- **D-51 Job page technical text**: Timeline summary shows raw ids ("ask:sess-finished-0001:1: accept"); time column has no date or timezone.
- **D-52 Seeded waiting job: layer2 `running` while job is `interrupted`**, because the startup sweep marks the job interrupted but not its layers (seed/data issue plus sweep gap). Also "interrupted" is how the waiting job appears in every screenshot, so a true `waiting_for_user` job is never shown at rest by the runner.
- **D-70 Inline styles instead of shared classes** (45 `style="..."` in templates: connectors 7, board 12, jobs 16, apps 8, questions 3). Missing in `app.css`: `.badge-info`, `.badge-ok`, `.callout`, board column (`.col`), `.htmx-indicator`, panel padding. Violates the style guide "tokens, no inline values".
- **D-71 `main.wide` achieved with `main:has()`** rather than a class on the template; relies on `:has()` support.
- **D-72 Seed lacks `_kind` on session questions**, so type filter on /questions cannot match them (dev data only).
- **D-73 `dev_ui` pytest marker is not registered** (`pyproject.toml` has only `testpaths`), producing warnings.
- **D-74 fcose layout not vendored** (only `cytoscape.min.js`); `graph_pane.js` silently falls back to `cose`, which gives the clumped layouts seen.

## Prioritised fix list for T113
1. D-01 styled 404 for app-detail (and keep the jobs not-found style).
2. D-36, D-53, D-17b: real error states on questions, board, job transcript, onboard.
3. D-50 job Layers table from events; D-52 sweep layers.
4. D-25 gap count: use exact subject match (or `group=` equality) for node question list.
5. D-32, D-35 questions gap card: collapse the edit form, hide the 0.00 badge.
6. D-15 disable answering for an interrupted session or explain.
7. D-60 Jobs nav entry, D-61 add `/jobs` to `pages.json`.
8. D-70/D-71 move inline styles and `main:has()` into `app.css` classes.
9. P2 polish: D-30 to D-34, D-22 to D-24, D-10 to D-16, D-37, D-72 to D-74.

## Overall verdict
Usable for the happy path (start, answer, graph update, job page, questions) with no 5xx and no console errors in seeded mode. Not shippable until the error-state gaps (D-01, D-36, D-53) and the misleading Layers table (D-50) are fixed.

## Resolved (T113)
Screenshots: `after-empty/`, `after-seeded/`, forced failures in `after-states/`.
- D-01 `after-empty/app-detail__empty.png` (styled 404). D-36 `after-states/questions__error.png`, `board__error.png`. D-53 `after-states/jobs-detail__error.png`.
- D-50 `after-seeded/job-finished__seeded.png` (layers and counts from events). D-15 `after-seeded/onboard-session-waiting__seeded.png` (answers disabled, Resume primary).
- D-32/D-35 `after-seeded/questions__seeded.png` (gap edit collapsed, no 0.00 badge). D-25 `after-states/graph__app-node-gaps.png` (exact subject list plus "N more belong to linked items").
- D-60/D-61 nav and `after-*/jobs__*.png`. D-17b `after-states/onboard__error.png`.
P2 also fixed in passing: D-10, D-11, D-12, D-13, D-16, D-20, D-21, D-23, D-24, D-30, D-31, D-33, D-34, D-37, D-70, D-71, D-22 (label ellipsis).
P2 left: D-02, D-14, D-18, D-38, D-40, D-51 (only date added), D-52 (display only; seed/sweep untouched), D-72, D-73, D-74.
