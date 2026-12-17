# Constellation standalone: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Constellation share into a standalone product. It gets two harness modes (claude-code and claude-sdk), vendors that are Claude MCP servers or Claude plugins, a non-blocking streaming chat agent, a data-driven graph with connection info on edges, and readable code.

**Architecture:** One FastAPI app and one Postgres. Constellation's own tools live in an MCP server mounted at `/mcp`. Both harness modes reach that server and the vendors' MCP servers the same way. A run's context is three skill layers: category skill, then the vendor's plugin skills, then the edge's `connection_info`.

**Tech Stack:** Python 3.12, FastAPI, psycopg 3, pydantic 2, `mcp` 2.x (`MCPServer`, streamable HTTP client, `OAuthClientProvider`), `claude-agent-sdk`, the `claude` CLI 2.1.x, `cryptography` (Fernet), Cytoscape.js and cytoscape-fcose (vendored), htmx, Playwright for the UI tests.

**Spec:** `docs/plans/2026-12-17-standalone-plan.md`

## Global Constraints

- Standalone: no company host names, Kerberos, internal gateway, or `/home/dabasp` paths. Nothing reads `~/.claude/.credentials.json`.
- `CONSTELLATION_HARNESS=claude-code|claude-sdk`; the default is `claude-code`. All live checks on this machine use claude-code.
- claude-code runs are stateless: `--setting-sources project,local`, `--strict-mcp-config`, and the built-in tools are off (`--tools ""`).
- Reads run freely. Every graph change made from chat, and every vendor write, goes through a proposal that a person accepts. Proposals never block a turn.
- Vendor tokens are stored only Fernet-encrypted with `CONSTELLATION_SECRET_KEY`. If the key is missing, token storage refuses; it never writes plaintext.
- Readability: no task-id references (`T40` and the like) in code or comments. Clear names (`args`, not `a`). A docstring on every module and public class or function, saying what it does and why. Each task applies this to every file it touches.
- New runtime dependencies are limited to `mcp` and `cryptography`.
- The test command is `dev/run-tests.sh`. The suite must stay green after every task.

## Review Focus

1. The `claude` CLI is missing or logged out → the chat shows one clear message naming the fix (`claude auth login`) and the turn ends without a crash. Test in Task 3.
2. A vendor token expires or is rejected mid-run → the vendor's status becomes `needs_login`, the agent gets a readable tool error, and neither logs nor events contain the token. Test in Task 6.
3. A bad plugin bundle (no manifest, a skill path that escapes the directory, a symlink outside it, a SKILL.md over 256 KB) → rejected with a clear error and nothing stored. Test in Task 5.
4. A proposal accepted twice, or accepted and rejected at the same time → applied exactly once, and the second call gets 409 `proposal_closed`. Test in Task 9.
5. A graph with 5,000 nodes → the graph page loads only a neighbourhood, and search answers from the index within the API limit. Tests in Task 2 (API) and Task 11 (UI).

## File structure (end state)

```
constellation/
  graph/        models (types as data), store, service, queries, migrations/010_types_as_data.sql
  harness/      base.py (RunRequest, RunEvent, RunResult, HarnessRuntime)
                claude_code.py, claude_sdk.py, scripted.py, select.py, model_access.py
  tools/        server.py (MCPServer at /mcp), run_tokens.py, graph_tools.py, scan_tools.py,
                proposal_tools.py, connection_tools.py
  vendors/      models.py, store.py, secrets.py, bundle.py, inspect.py, oauth.py, client.py,
                skill_stack.py, library/{notion,slack,atlassian,constellation-local}/,
                local_server/ (stdio MCP server of the native tools)
  skills/categories/<docs|comms|tracking|logs|alerts|source|runtime|cost>/SKILL.md
  chat/         runner.py, proposals.py, prompt.py
  onboarding/   orchestrator.py (layers 1-3, model layer through the runtime)
  scanners/  questions/  board/  agents/  sessions/ (event log only)
  api/routers/  chat, vendors, oauth, graph, sessions, questions, tasks, agents, pages_*
  ui/static/graph/graph_view.js (one component), vendor/{cytoscape,layout-base,cose-base,cytoscape-fcose}.js
```

Deleted:
- `connectors/` (base, registry, skillchain, tools, mcp_remote, categories/*/interface.py, plugins/*): the category skills move to `skills/`, and the native tools move to `vendors/local_server/`
- `harness/onboarding/ask.py` and its blocking waits (`sessions/broker.py`)
- `harness/credentials.py` (becomes `harness/model_access.py`)
- the radar and superset plugins
- the `/onboard` and `/questions` pages

---

### Task 1: Standalone repository and cleanup

**Files:**
- Create: `.gitignore`, `README.md`
- Modify: `Dockerfile`, `docker-compose.yml`, `.env.example`, `pyproject.toml`, `DESIGN.md`, `docs/model-access.md`
- Delete:
  - `.remember/`
  - `docs/ui-review/` except `REVIEW.md` and `final-seeded/`
  - `connectors/plugins/alerting/radar`, `connectors/plugins/cost_observability/superset`, and their tests
  - `tests/scanners/adapters/test_crg.py::test_real_*` and `test_repo_pollution_removed` (fixtures were not shared)
  - `tests/contracts/test_session_contracts.py` (it reads the missing `tasks/CONTRACTS.md`)
- Test: `tests/e2e/test_done_means.py::test_no_secrets_in_repo`, plus a new `tests/test_standalone.py`

- [ ] Step 1: `git init`. First commit: the code as shared (minus `.remember/`), so later diffs are reviewable.
- [ ] Step 2: Write `tests/test_standalone.py::test_no_company_references`. It greps the package, tests, docs, Dockerfile, compose and `.env.example` for `ia55`, `devex`, `dabasp`, `radar`, `kerberos`, `krb5`, `Chotu` (case-insensitive) and asserts no hits, ignoring `docs/plans/`. Run it; expect it to FAIL.
- [ ] Step 3: Remove the matches:
  - Dockerfile: drop krb5 and curl-gssapi.
  - compose: repos path from `${CONSTELLATION_REPOS:?set CONSTELLATION_REPOS}`; no credentials mount.
  - `.env.example`: generic.
  - Move `httpx` (already a runtime dependency) as is. Add `mcp>=2.3,<3` and `cryptography>=44`. Register the `dev_ui` pytest marker.
- [ ] Step 4: Fix `test_no_secrets_in_repo` by replacing the token-looking literal in `tests/harness/chat/test_chat_tools.py` with an obviously fake value built at runtime.
- [ ] Step 5: Run `dev/run-tests.sh -q --ignore=tests/ui_visual`. Expected: 0 failed.
- [ ] Step 6: Commit `chore: make constellation standalone`.

### Task 2: Graph types as data, connection info on edges, indexed search

**Files:**
- Create: `constellation/graph/migrations/010_types_as_data.sql`
- Modify: `graph/models.py`, `graph/store.py`, `graph/service.py`, `graph/queries.py`, `api/routers/graph.py`, `questions/service.py`, `chat` apply path (`harness/chat/apply.py` until Task 9 moves it)
- Test: `tests/graph/test_types_as_data.py`, `tests/graph/test_search.py`, `tests/api/test_graph.py`

**Interfaces:**
- Produces:
  - `Node.type: str` and `Edge.type: str`, validated against the `node_types` and `edge_types` tables. `NodeType` and `EdgeType` stay as StrEnum constants for the built-in types.
  - `Edge.connection_info: str` (markdown, empty by default).
  - `edge_types.category TEXT NULL`.
  - `GraphService.search(query: str, *, type: str | None = None, limit: int = 25) -> list[Node]`
  - `GraphService.type_registry() -> TypeRegistry`, where `TypeRegistry.node_types: list[str]` and `TypeRegistry.edge_types: list[EdgeTypeInfo(name, category, description, pairs)]`
  - `GET /api/types`
  - `GET /api/search?q=&type=&limit=`
  - `PATCH /api/edges/{id}/connection-info {text}`

- [ ] Step 1: Write the failing tests:
  - `test_custom_node_type_insertable`: insert the row `node_types('service_bus')`, then upsert a node of type `service_bus`; it succeeds.
  - `test_unknown_node_type_rejected`: raises `ValueError` naming the type.
  - `test_edge_category_mapping`: `documented_in→docs`, `notifies_via→comms`, `logs_in→logs`, `alerts_to→alerts`, `tracked_in→tracking`, `costs_in→cost`, `hosted_in→source`, `observed_in→runtime`.
  - `test_connection_info_roundtrip`
  - `test_search_uses_trigram`: 5,000 nodes; `search("pay")` returns at most 25 results, ranked by similarity, with the exact-prefix match first.
  - `test_app_gap_count_excludes_children` (D-25): `/api/questions?subject_id=` is an exact match.
  - `test_accept_nameless_node_proposal` (the 422): the name is derived from the id.
  - `test_accepted_fact_not_low_confidence`: after acceptance, confidence is 1.0 and it is absent from `low_confidence`.
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Write migration 010:
  - `CREATE EXTENSION IF NOT EXISTS pg_trgm`
  - a `node_types(name PK, description)` table, seeded with the 7 built-in types
  - drop the nodes CHECK and add an FK to `node_types`
  - add `edge_types.category`, seeded per the mapping above
  - add `edges.connection_info TEXT NOT NULL DEFAULT ''`
  - GIN trigram indexes on `nodes.name` and `nodes.id`
- [ ] Step 4: Make the models accept `str` types, with validation in the service using the cached registry. Replace every `.type.value` with `.type`. Add the API routes. Fix D-25 by giving questions an exact-match `subject_id` filter, used by the graph UI. Fix the nameless node in the answer path (the name comes from the id suffix).
- [ ] Step 5: Run the full suite; expect green.
- [ ] Step 6: Commit `feat(graph): types as data, connection info on edges, indexed search`.

### Task 3: Harness runtimes (claude-code, claude-sdk, scripted)

**Files:**
- Create: `harness/claude_code.py`, `harness/claude_sdk.py` (replaces `harness/runtime.py`), `harness/scripted.py` (replaces `stub.py`), `harness/select.py`, `harness/model_access.py` (replaces `credentials.py`)
- Modify: `harness/base.py`, `agents/runner.py`, `api/app.py`
- Test: `tests/harness/test_claude_code.py` (a fake `claude` script on PATH that emits recorded stream-json), `tests/harness/test_claude_sdk.py` (SDK `query` monkeypatched), `tests/harness/test_model_access.py`

**Interfaces:**
- Produces (in `harness/base.py`):
  - `McpServerConfig = dict` (Claude MCP config shape: `{"type":"http","url":..., "headers":{...}}` or `{"type":"stdio","command":..., "args":[...], "env":{...}}`)
  - `RunRequest(system_prompt: str, prompt: str, session_id: str | None, resume: bool, mcp_servers: dict[str, McpServerConfig], plugin_dirs: list[Path], allowed_tools: list[str], model: str | None, max_turns: int, max_budget_usd: float | None)`
  - `RunEvent(kind: Literal["text_delta","text","tool_use","tool_result","result","error"], data: dict)`
  - `RunResult(ok: bool, output: str, session_id: str | None, turns: int, cost_usd: float | None, error: str | None, error_code: str | None)`
  - `class HarnessRuntime(Protocol): name: str; async def run(self, request: RunRequest, on_event: Callable[[RunEvent], Awaitable[None]] | None = None) -> RunResult; def readiness(self) -> Readiness`
  - `Readiness(ok: bool, mode: str, message: str)`
  - `select.runtime_from_settings(settings) -> HarnessRuntime`
- claude-code argv (exact):
  `claude -p --output-format stream-json --verbose --include-partial-messages --setting-sources project,local --strict-mcp-config --tools "" --mcp-config <tmpfile> --allowedTools <comma list> [--plugin-dir D]... [--model M] --max-turns N --system-prompt <text> (--session-id ID | --resume ID)`. The prompt goes on stdin. The process runs in an empty temp working directory.
- claude-code readiness: `claude auth status --json` with `loggedIn`. The message when logged out is `Claude Code is not logged in: run "claude auth login" on the host.` When the binary is missing: `Claude Code CLI not found: install it or set CONSTELLATION_CLAUDE_BIN.`
- claude-sdk readiness: `model_access()`. It is the old provider order without the internal gateway and without `claude_login`: `ANTHROPIC_BASE_URL`+`ANTHROPIC_AUTH_TOKEN`, then `ANTHROPIC_API_KEY`, then Bedrock, then Vertex.

- [ ] Step 1: Write the failing tests:
  - `test_argv_exact`
  - `test_stream_maps_deltas_tools_result_and_session_id` (uses a recorded stream-json fixture captured once from the real CLI with a trivial prompt and stored in `tests/harness/fixtures/claude_stream.jsonl`)
  - `test_resume_used_when_session_known`
  - `test_missing_binary_readiness`
  - `test_logged_out_readiness`
  - `test_nonzero_exit_reports_stderr_tail_without_env`
  - `test_sdk_maps_same_events`
  - `test_select_default_is_claude_code`
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement the runtimes. Write the MCP config to a 0600 temp file that is deleted after the run. Never put headers on argv.
- [ ] Step 4: Switch `agents/runner.run_agent` to `RunRequest` and the result shape, keeping its caps and its run records.
- [ ] Step 5: Run the suite; expect green. Run one live check: `CONSTELLATION_HARNESS=claude-code python -m constellation.harness.select --smoke` prints `ok` and a session id.
- [ ] Step 6: Commit `feat(harness): claude-code and claude-sdk runtimes behind one interface`.

### Task 4: Constellation tools as an MCP server at `/mcp`

**Files:**
- Create:
  - `tools/server.py`, `tools/run_tokens.py`, `tools/graph_tools.py`, `tools/scan_tools.py`
  - `tools/proposal_tools.py`
  - `chat/proposals.py`: the table (migration `012_proposals.sql`) and `ProposalService.create`. Task 9 adds `decide`.
  - `tools/connection_tools.py` (filled in Task 8)
- Delete: `harness/tools.py`, `harness/chat/tools.py`, `harness/onboarding/tools.py` (their behaviour moves here, with readable names)
- Modify: `api/app.py` (mount)
- Test: `tests/tools/test_server.py`, `tests/tools/test_graph_tools.py`

**Interfaces:**
- Produces:
  - `RunTokens.issue(context: RunContext, ttl_s: int = 3600) -> str`
  - `RunTokens.resolve(token) -> RunContext | None`
  - `RunTokens.revoke(token)`
  - `RunContext(run_id: str, chat_id: str | None, job_id: str | None, application_id: str | None, may_write_model_facts: bool)`
  - `constellation_mcp_config(base_url: str, token: str) -> McpServerConfig` (http, `Authorization: Bearer`)
  - Tool names (server `constellation`):
    - reads: `list_applications`, `get_application`, `search_graph`, `explain`, `list_gaps`, `list_questions`
    - actions: `start_scan`, `show_in_graph`, `propose_graph_change`, `propose_answer`, `record_model_fact` (only when `may_write_model_facts`), `create_question`
  - Each tool carries MCP annotations (`readOnlyHint` on reads).

- [ ] Step 1: Write the failing tests, using an `mcp` client over the ASGI app (httpx2 ASGI transport):
  - `test_rejects_missing_or_unknown_token` (401)
  - `test_lists_tools_with_read_only_hints`
  - `test_search_graph_returns_scrubbed_briefs`
  - `test_record_model_fact_refused_without_permission`
  - `test_record_model_fact_caps_confidence_at_0_85`
  - `test_propose_graph_change_creates_proposal_and_returns_immediately` (returns `{"proposal_id", "status":"pending"}`)
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement `MCPServer("constellation")` with `streamable_http_app()` mounted at `/mcp`. A token check middleware resolves the `RunContext` into a contextvar that the tools read. Keep the old scrubbing and privacy-gate behaviour for each tool.
- [ ] Step 4: Run the suite; expect green.
- [ ] Step 5: Commit `feat(tools): constellation tools served over MCP for both harness modes`.

### Task 5: Vendors core: bundles, inspection, store, API

**Files:**
- Create: `vendors/models.py`, `vendors/store.py`, `vendors/bundle.py`, `vendors/inspect.py`, `graph/migrations/011_vendors.sql`, `api/routers/vendors.py`
- Test: `tests/vendors/test_bundle.py`, `tests/vendors/test_inspect.py`, `tests/vendors/test_vendors_api.py`, plus fixture bundles under `tests/vendors/fixtures/`

**Interfaces:**
- Produces:
  - `Vendor(id: str, name: str, kind: Literal["mcp","plugin"], source: str, plugin_dir: Path | None, servers: dict[str, McpServerConfig], categories: list[str], auth: Literal["oauth","token","none"], status: Literal["added","needs_login","ready","error","disabled"], tools: list[VendorTool], skills: list[SkillInfo], checked_at, error: str | None, drift: list[str])`
  - `VendorTool(server: str, name: str, description: str, access: Literal["read","write"], access_overridden: bool)`
  - `SkillInfo(name, description, path)`
  - `bundle.read_plugin(path: Path) -> PluginManifest`, which raises `BundleError`. It reads `.claude-plugin/plugin.json`, `skills/*/SKILL.md` frontmatter and `.mcp.json`. Rejects: missing manifest, a path escaping the root, a symlink out of the root, a SKILL.md over 256 KB.
  - `bundle.fetch(source: str, dest_root: Path) -> Path`: copies a local dir or `git clone --depth 1` a git URL into `data/vendors/<id>`.
  - `inspect.list_tools(server: McpServerConfig, headers: dict) -> list[VendorTool]`. Access is `read` only if `readOnlyHint` is true; otherwise `write`.
  - `VendorStore` CRUD.
  - API:
    - `POST /api/vendors {source, kind, name?, categories?}`
    - `GET /api/vendors`
    - `GET /api/vendors/{id}`
    - `POST /api/vendors/{id}/inspect`
    - `PATCH /api/vendors/{id}` (categories, tool access overrides, disabled)
    - `POST /api/vendors/{id}/update`
    - `DELETE /api/vendors/{id}`
  - Drift: inspect compares the tool names and access with the stored ones and fills `drift`, for example `["added: notion-search", "removed: x", "now write: y"]`.

- [ ] Step 1: Write the failing tests for each rejection case (Review Focus 3), manifest parsing, readOnlyHint classification, a person's override surviving a re-inspect, drift detection, and the API round trip. Use a local stdio MCP test server (`tests/vendors/fixtures/echo_server.py`, two tools, one read-only).
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement.
- [ ] Step 4: Run the suite; expect green.
- [ ] Step 5: Commit `feat(vendors): onboard and maintain vendors (MCP servers and Claude plugins)`.

### Task 6: Vendor login: OAuth and static tokens, encrypted

**Files:**
- Create: `vendors/secrets.py`, `vendors/oauth.py`, `vendors/client.py`, `api/routers/oauth.py`
- Modify: `vendors/store.py` (a `vendor_tokens` table in migration 011)
- Test: `tests/vendors/test_secrets.py`, `tests/vendors/test_oauth.py` (a fake authorization server and protected resource built with `mcp.server.auth` or plain Starlette routes), `tests/vendors/test_client.py`

**Interfaces:**
- Produces:
  - `secrets.encrypt(text) -> bytes` and `decrypt(bytes) -> str`. Both raise `SecretKeyMissing` when `CONSTELLATION_SECRET_KEY` is unset.
  - `PostgresTokenStorage(vendor_id, server)`, which implements `mcp.client.auth.TokenStorage`
  - `oauth.start(vendor_id, server) -> authorize_url`
  - `GET /oauth/callback?code&state`, which completes the pending flow (an in-process future keyed by `state`) and then sets the vendor to `ready`
  - `POST /api/vendors/{id}/token {server, token}` for a static token
  - `client.call_tool(vendor_id, server, tool, args) -> ToolOutcome(ok, content, error)`. On 401 it sets `needs_login` and returns `error="login expired: reconnect the vendor"`.
  - `client.auth_headers(vendor_id, server) -> dict`, used by Task 8 to inject headers into run configs. It refreshes through the provider when needed.
  - `POST /api/vendors/{id}/test`: the first read tool with empty args, or the read tool the person names.
  - The redirect URI is `{CONSTELLATION_PUBLIC_URL}/oauth/callback`; the default `CONSTELLATION_PUBLIC_URL` is `http://127.0.0.1:8100`.

- [ ] Step 1: Write the failing tests:
  - `test_encrypt_roundtrip`
  - `test_refuses_without_key`
  - `test_oauth_flow_pkce_and_resource_metadata` (fake authorization server)
  - `test_401_marks_needs_login_and_hides_token` (Review Focus 2: assert the token string is absent from the logs captured by caplog and from stored events)
  - `test_static_token_header`
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement with `OAuthClientProvider`. Client registration order: pre-registered client id if configured on the vendor, then a CIMD URL if `CONSTELLATION_PUBLIC_URL` is https, then dynamic registration.
- [ ] Step 4: Run the suite; expect green.
- [ ] Step 5: Commit `feat(vendors): OAuth and token login with encrypted storage`.

### Task 7: Built-in vendor library and category skills

**Files:**
- Create:
  - `vendors/local_server/__main__.py` (a stdio `MCPServer` named `local`, exposing the native tools: `kubectl_*`, `opensearch_*`, `gitlab_*`, `webhook_post` (write), `markdown_*`)
  - `vendors/library/constellation-local/{.claude-plugin/plugin.json,.mcp.json,skills/<tool>/SKILL.md}`
  - `vendors/library/notion/...`, whose `.mcp.json` is `{"mcpServers":{"notion":{"type":"http","url":"https://mcp.notion.com/mcp"}}}`, plus a skill
  - `vendors/library/slack/...`: the official Slack MCP URL, verified at implementation time and recorded in the skill
  - `vendors/library/atlassian/...` (`https://mcp.atlassian.com/v1/mcp`, with skills for Confluence and Jira)
  - `skills/categories/<docs|comms|tracking|logs|alerts|source|runtime|cost>/SKILL.md`, carrying over the existing category skill text, generalised
- Delete: `constellation/connectors/` (whole package) and `tests/connectors/` (their behaviour tests move to `tests/vendors/local_server/`)
- Modify: the startup seed. Library vendors are registered once as `added`; `constellation-local` starts `ready`.
- Test: `tests/vendors/local_server/test_*.py` (the old kubectl, opensearch, gitlab, markdown and webhook tests ported onto the MCP tools, keeping the old recorded fixtures), `tests/vendors/test_library.py` (every library bundle passes `read_plugin`)

- [ ] Step 1: Port the tests first, so the old assertions run against the MCP tools; expect FAIL.
- [ ] Step 2: Implement the server by moving the plugin method bodies into tools. Keep `scrub`, which moves to `constellation/redaction.py`. Write tools get `readOnlyHint=False`.
- [ ] Step 3: Run the suite; expect green.
- [ ] Step 4: Commit `feat(vendors): built-in vendor library; native tools served over MCP`.

### Task 8: Skill stack per edge and run assembly

**Files:**
- Create: `vendors/skill_stack.py`
- Modify: `tools/connection_tools.py`
- Test: `tests/vendors/test_skill_stack.py`

**Interfaces:**
- Produces:
  - `ConnectorRef(edge_id, edge_type, category, connector_id, vendor_id, connection_info)`. A connector node's props carry `vendor_id` and an optional `account` label.
  - `connections_for(graph, application_id) -> list[ConnectorRef]`
  - `skill_stack(ref) -> str`, which returns the category skill text, then a line naming the vendor's skills (loaded natively from its plugin), then the edge's `connection_info`, each under a heading.
  - `run_assembly(graph, vendors, run_context) -> RunAssembly(mcp_servers, plugin_dirs, allowed_tools, prompt_skill_index: str)`. It covers every ready vendor attached to the context's application, or all ready vendors when there is no application. `allowed_tools` holds the `mcp__<server>__<tool>` names of read tools only, plus Constellation's tools.
  - The MCP tools `list_connections(app_id)` and `load_connection(edge_id) -> skill_stack`, plus `propose_vendor_action(vendor_id, server, tool, args, reason)`, which creates a proposal of kind `vendor_write`.

- [ ] Step 1: Write the failing tests:
  - `test_stack_order_category_vendor_connection_info`
  - `test_write_tools_never_in_allowed_tools`
  - `test_disabled_or_needs_login_vendor_excluded_with_note`
  - `test_headers_injected_not_in_prompt`
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement.
- [ ] Step 4: Run the suite; expect green.
- [ ] Step 5: Commit `feat: assemble runs from the category, vendor and connection layers`.

### Task 9: Chat runner redesign and onboarding on the new runtime

**Files:**
- Create: `chat/runner.py` and `chat/prompt.py` (moved from `harness/chat/` and rewritten). `chat/proposals.py` gains `decide`.
- Modify:
  - `api/routers/chat.py`
  - `api/routers/sessions.py`: SSE stays; the answer route maps to proposals and questions
  - `onboarding/orchestrator.py` (moved from `harness/onboarding/`): layer 2 goes through `HarnessRuntime` with `may_write_model_facts=True`, and `ask_user` becomes `create_question`, non-blocking
  - `sessions/` (delete `broker.py`, the waiting machinery and `waiting_for_user`)
- Test: `tests/chat/test_runner.py`, `tests/chat/test_proposals.py`, `tests/onboarding/test_orchestrator.py` (ported), and `tests/e2e/test_session_flow.py`, updated

**Interfaces:**
- Produces:
  - `proposals` table: `(id, chat_id, kind graph_change|answer|vendor_write, payload jsonb, reason, status pending|accepted|rejected|applied|failed, outcome jsonb, created_at, decided_at, decided_by)`
  - `ProposalService.create(...)`
  - `ProposalService.decide(id, action: accept|reject|edit, value, by) -> Proposal`. It is idempotent, using a CAS on `status='pending'`; anything else raises `ProposalClosed` → 409 `proposal_closed`.
  - Accept actions: `graph_change` → locked user fact; `answer` → `QuestionService.answer`; `vendor_write` → `client.call_tool`, with the outcome stored.
  - `POST /api/chat/{id}/proposals/{pid}` `{action, value?}`
  - Chat events: `user_message`, `message_delta {text}`, `message {text}`, `tool {name, summary}`, `proposal {id, kind, payload, reason}`, `proposal_decided {id, status, outcome}`, `error {code, message}`, `turn {state, n}`
  - Each chat stores `params.harness_session_id`. Every turn after the first is sent with `resume`. The prompt for the next turn lists the proposals decided since the last turn.
  - Chat status is only `idle` or `running`. A restart sweeps `running` to `idle` and emits `error {code: "interrupted"}`.

- [ ] Step 1: Write the failing tests:
  - `test_turn_streams_deltas_then_message`
  - `test_second_turn_resumes_session`
  - `test_proposal_does_not_block_turn`
  - `test_accept_twice_409` (Review Focus 4)
  - `test_concurrent_accept_reject_applies_once`
  - `test_vendor_write_accept_calls_tool_once`
  - `test_decided_proposals_reported_next_turn`
  - `test_not_ready_harness_message` (Review Focus 1, at the chat level)
  - onboarding: `test_layer2_through_runtime_writes_model_facts`, `test_layer2_question_is_non_blocking`
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement with a ScriptedRuntime in tests. The generic persona prompt lives in `chat/prompt.py`.
- [ ] Step 4: Run the suite; expect green.
- [ ] Step 5: Commit `feat(chat): resumable streaming chat with non-blocking proposals`.

### Task 10: Readability pass over the untouched modules

**Files:**
- Modify: `scanners/**`, `board/**`, `agents/**`, `questions/**`, `sessions/**`, `graph/**`, `api/routers/**`, `config.py`, `__main__.py` (whatever earlier tasks did not already rewrite)
- Test: the existing suite, plus `tests/test_standalone.py::test_no_task_ids` (regex `\bT\d{2,3}\b` across `constellation/`, no hits)

- [ ] Step 1: Add `test_no_task_ids`; expect FAIL.
- [ ] Step 2: Apply the rules:
  - module docstrings say what the module does and why
  - names say what they hold
  - single-letter or underscore-letter names only for loop indices
  - functions over about 60 lines are split where a split clarifies
  - no behaviour change
- [ ] Step 3: Run the suite; expect green.
- [ ] Step 4: Commit `refactor: readable names and comments throughout`.

### Task 11: UI: one graph view, chat streaming, vendors page

**Files:**
- Create:
  - `ui/static/graph/graph_view.js` (replaces `graph/graph.js` and `workspace/graph_pane.js`)
  - `ui/static/graph/vendor/{layout-base,cose-base,cytoscape-fcose}.js`, downloaded from npm at pinned versions with the version noted in a header comment
  - `ui/templates/vendors/{index,detail}.html`, `ui/static/vendors/vendors.js`
- Modify: `ui/templates/base.html` (nav: Chat, Graph, Apps, Vendors, Board, Jobs), `chat/chat.js` (deltas, proposal cards, decided state), `graph.html`
- Delete: `workspace/*`, `templates/workspace/`, `templates/questions/`, `templates/connectors/`, `pages_workspace.py`, `pages_questions.py`, `pages_connectors.py`, and their UI tests (replaced)
- Test: `tests/ui/test_vendors_page.py`, `tests/ui/test_graph_page.py` (updated), `tests/ui_visual/test_graph_view.py`, `tests/ui_visual/test_chat_flow.py` (updated), `tests/ui_visual/test_vendor_flow.py`

**Interfaces:**
- Consumes: `/api/types`, `/api/search`, `/api/applications/{id}/neighborhood?depth&types`, the connection-info PATCH, `/api/vendors*`, the chat events.
- Produces: `GraphView.mount(el, {rootId, depth, editable}) -> {focus(id), refresh(), on(event, cb)}`, with the fcose layout, node click → expand neighbours, type filter chips, a search box and an edge panel holding the connection_info editor (markdown textarea, save).

- [ ] Step 1: Write the failing Playwright tests:
  - `test_fcose_layout_active` (`cy.layout` name)
  - `test_expand_on_click_adds_neighbours`
  - `test_large_graph_loads_neighbourhood_only` (seed 5,000 nodes; the page has at most 200 elements after load; Review Focus 5)
  - `test_edit_connection_info_persists`
  - `test_chat_streams_and_proposal_accept` (ScriptedRuntime)
  - `test_vendor_add_inspect_test_flow` (fixture stdio vendor)
- [ ] Step 2: Run them; expect FAIL.
- [ ] Step 3: Implement. Reuse `app.css` tokens; no inline styles.
- [ ] Step 4: Run the full suite including `tests/ui_visual`, then the screenshots with `dev/ui/shots.py` and review them (empty, seeded, error).
- [ ] Step 5: Commit `feat(ui): shared graph view, streaming chat, vendors page`.

### Task 12: Serve on Tailscale, with the family apps as the acceptance test

The owner's test: onboard the family apps in `/home/parikshit/code/*` and ask what Constellation can tell about them.

- **Deployment on this machine:**
  - The app runs as a **host process** (claude-code mode needs the host's `claude` login), under a systemd user unit `constellation.service`, on `127.0.0.1:7811`.
  - Postgres runs from compose `db`, published on `127.0.0.1:55443`, with its own volume.
  - `tailscale serve --bg --https=8459 http://127.0.0.1:7811` (the owner asked for this).
  - `CONSTELLATION_PUBLIC_URL=https://parikshit-latitude-5491.tailf8b77e.ts.net:8459`
  - `CONSTELLATION_REPOS_ROOT=/home/parikshit/code`
- **Host check:** a Host allowlist (Starlette `TrustedHostMiddleware`, from `CONSTELLATION_ALLOWED_HOSTS`) guards against DNS rebinding. Without it, the open tailnet port would accept requests under any host name.
- **Scanner readiness for the family apps:** Node/ESM services, `compose.yml` (not only `docker-compose.yml`), `AGENTS.md`/`CLAUDE.md` as docs, and the shared Postgres described in `datastore/apps.json` as a dependency hint. Add a test, `tests/scanners/test_family_layout.py`, on a fixture copied from the shape of one family app (no real data).
- **Acceptance run:**
  - Onboard hub, pulse, tijori, job-hunter and notes from chat.
  - Then ask: "what does pulse depend on?", "who/what owns tijori?", "which apps share the Postgres server?" and "where are tijori's docs?".
  - Record the answers in `docs/done-check.md`.

### Task 13: Docs, container and the live journey

**Files:**
- Modify: `README.md`, `DESIGN.md` (rewritten to the end state), `docs/model-access.md` (two modes), `Dockerfile`, `docker-compose.yml`, `docs/done-check.md`
- Test: `tests/e2e/test_done_means.py` (updated), `tests/e2e/test_live_journey.py` (marker `live`, skipped unless `CONSTELLATION_LIVE=1`)

- [ ] Step 1: Write `test_live_journey`. In claude-code mode it scans `fixtures/sample-app` from chat, then asks "who owns sample-app?". It asserts a streamed reply, plus a proposal or an answer that names the owner from CODEOWNERS.
- [ ] Step 2: Run the live journey on this machine with `CONSTELLATION_LIVE=1`; record the result in `docs/done-check.md`.
- [ ] Step 3: Container: the image includes the CLI that the SDK bundles. Document that claude-code mode in the container needs a mounted Claude config directory (unverified), and that claude-sdk mode needs API credentials. Run `docker compose build` and the health check.
- [ ] Step 4: Final full run of `dev/run-tests.sh`. Commit `docs: standalone design, model access, done check`.
