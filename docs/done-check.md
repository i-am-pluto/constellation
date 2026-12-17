# Done-means evidence log (T114, 2026-12-17)

Scratch stack: `docker compose -p constellation-check up -d --build` with `CONSTELLATION_HOST_PORT=8110`, run as the host uid (not 10001). Torn down with `down -v`.

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Person starts a session, watches, answers inline, answer lands live, survives rescan and restart | PASS (scripted runtime and real model); browser click-through by a person NEEDS HUMAN | `tests/e2e/test_session_flow.py` (start, SSE, question, answer, `graph_change`, rescan, restart, answer while interrupted, resume, not re-asked). Real container with the gateway token: job went `running` -> `waiting_for_user` (1 question), `docker restart` -> `interrupted` with the question `open`, `resume` -> `completed` (layer 2: 6 turns, 1 model node, 1 model edge). Playwright flow `tests/ui_visual/test_workspace_flow.py` passes. |
| 2 | No credentials -> `partial` with a clear message | PASS | Real container with `DEVEX_AI_GATEWAY_TOKEN` empty: status `partial`, error `layer2_infer skipped: no model credentials (set ANTHROPIC_API_KEY, DEVEX_AI_GATEWAY_TOKEN, or Bedrock/Vertex variables)`, layer1 and layer3 `succeeded`, layer2 `skipped`, `error_code=no_model_credentials`. Same asserted in `test_no_credentials_job_is_partial_with_clear_message`. |
| 3 | Screenshots of every page reviewed | PASS (T112/T113) | `docs/ui-review/REVIEW.md`; P2 items still open are listed there. |
| 4 | Gap fixed in under a minute | NEEDS HUMAN | `docs/human-timing.md` |
| 5 | Full suite passes incl. UI tests | PASS | `dev/run-tests.sh -q -rfs` (venv with Playwright and Chromium): `510 passed, 4 warnings in 126.79s`, 0 failed, 0 skipped. Warnings: unregistered `dev_ui` marker. |
| 6 | Unverified connectors labelled | PASS | `/api/connectors/plugins`: verified=true radar, webhook, markdown, jira; false slack, kubectl, opensearch, gitlab. `/connectors` page shows the badges and a banner (`docs/ui-review/final-seeded/connectors__seeded.png`). |

Image: `docker run --rm constellation:local pip list | grep -i playwright` -> `playwright not in image`. Bundled Claude CLI: ELF x86_64, glibc (Debian 13), `claude --version` 2.1.351 runs. curl 8.14.1 features include GSS-API, SPNEGO, Kerberos. `klist` (krb5 1.21.3) present, `/etc/krb5.conf` written. Container ran as uid 1671025728; health ok, scan and real-model run worked.

Open defects found (not patched, owners named in the final report): `superset` plugin fails to import in the image (`httpx` is dev-only); answering a proposed node with no `name` returns 422 `bad_answer`.
