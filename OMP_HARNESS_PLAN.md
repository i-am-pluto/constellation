# omp as Constellation's default harness

## Context
Constellation (`/home/parikshit/code/constellation`, Python 3.12, FastAPI) runs agents through `HarnessRuntime` (`constellation/harness/base.py`), today `claude-code` (default) or `claude-sdk`. Move chat, onboarding and `POST /api/agents/{key}/run` to `omp` as the default harness, using the host's omp config, with a curated Settings page whose changes apply to Constellation only. Keep both Claude runtimes selectable. Loops (the scheduled-agent feature) are deprecated: switched off, code and tables kept. No subagents in this change.

Recommendation given to the user: yes, with risks: the host's omp is signed in with a Claude subscription, and Anthropic's terms reserve subscription OAuth for Claude Code/native apps (an API key avoids this; `claude-code` remains the fallback); omp auto-updates here, so its RPC protocol can drift.

## Verified omp facts (omp 19.8.14; probed this way, do not re-derive)
- `omp --mode rpc --no-ui --no-tools --no-context-files --no-rules --no-skills --no-extensions` + `set_host_tools` => the model sees exactly the host tools; no user AGENTS.md/RULES.md in the system prompt.
- Frames: `ready` -> responses `{id,type:"response",success,...}` -> `message_update.assistantMessageEvent{type:"text_delta",delta}` -> `message_end.message{role:"assistant",content:[{type:"text",text}|{type:"toolCall",id,name,arguments}],usage.cost.total,stopReason:"toolUse"|"stop"|"error"}` -> `host_tool_call{id,toolCallId,toolName,arguments}` -> ... -> `prompt_result{id,status:"completed"|"aborted"|"error",error?{message,code?}}`. Host answers `{"type":"host_tool_result","id":...,"result":{"content":[{"type":"text","text":...}]},"isError":bool}` (`isError` top-level). Host tool names may not start with `mcp__`. See `omp://rpc.md`.
- `--config <file>` overlay (JSON is valid) deep-merges over `~/.omp/agent/config.yml`; `--model @slow` resolves the role including its `:level` suffix; an unset role fails with `Model "@x" not found`.
- **omp expands `@path` in a user prompt and attaches that host file** (also inside quotes/backticks). `@` followed by U+200B is not expanded. A multi-line literal `--system-prompt` value is not expanded and not read as a file.
- `omp models --json` returns `{"models":[{selector,name,thinking:[...]}]}`, empty when not signed in. `omp config list --scope global --json` returns `{"<dotted.key>":{value,...}}`.

## Approach

Order: 1 → 2 → 3 → 4 (tree builds after each); 5 is independent; 6 last.

### 1. Run purpose on `RunRequest`
- `harness/base.py`: add `purpose: str = "agent"` to `RunRequest`.
- `agents/runner.py::run_agent`: in the existing `model_copy(update=...)` set `"purpose"` from `trigger`: `{"chat":"chat","onboard":"onboarding","resume":"onboarding","schedule":"loop","api":"agent"}.get(trigger, "agent")`. Claude runtimes ignore it.

### 2. `constellation/harness/omp_settings.py` (new; no equivalent exists)
- `ROLES = ("default","smol","slow","plan","task")`, `RUN_KINDS = ("chat","onboarding","agent")`, `DEFAULT_RUN_ROLES = {"chat":"default","onboarding":"task","agent":"default","loop":"task"}`, `THINKING = ("off","minimal","low","medium","high","xhigh","max")`.
- `class OmpSettings(BaseModel)`: `model_roles: dict[str,str] = {}`, `fallback_chains: dict[str,list[str]] = {}`, `default_thinking_level: str | None`, `run_roles: dict[str,str] = {}`, `max_cost_usd: float | None` (`gt=0`).
- `class OmpSettingsStore(data_dir: Path)`: file `<data_dir>/omp/settings.json`; `load()` returns defaults when missing; unreadable/invalid file raises `ValueError` naming the path (the run fails with it; never silently ignore). `save()` writes a temp file (0600) then `os.replace`.
- `overlay(settings) -> dict`: always `{"tools":{"approvalMode":"yolo"},"memory":{"backend":"off"},"advisor":{"enabled":False},"autolearn":{"enabled":False},"magicKeywords":{"enabled":False}}` (yolo is safe: only host tools exist; any other mode would block them under `--no-ui`); add `modelRoles`, `retry.fallbackChains` (nested), `defaultThinkingLevel` only when set.
- `list_models(binary) -> list[dict]` (`omp models --json`) and `global_config(binary) -> dict` (`omp config list --scope global --json`, returns `modelRoles`, `defaultThinkingLevel`, `retry.fallbackChains`, `{}` for absent): `subprocess.run`, timeout 30, env `child_env()`; non-zero exit or bad JSON raises `RuntimeError`.
- `effective_roles(global_cfg, settings) = {**global modelRoles, **settings.model_roles}`.
- `config.py`: `data_dir(env: Mapping[str,str] | None = None)`.

### 3. `constellation/harness/omp.py`: `OmpRuntime(binary=None, settings: OmpSettingsStore)`, `name = "omp"`
Reuse: `vendors/inspect.py::open_session` (MCP client for stdio and http), `vendors/bundle.py::read_plugin` (skills), `redaction.scrub`, `config.child_env`, `stream.MAX_TOOL_RESULT_CHARS` and `stream._tool_result_text` (rename to `tool_result_text`, update its one use). Model the process handling on `claude_code.py` (`limit=16 MiB`, kill in `finally`, stderr read task, 500-char scrubbed tail).

**readiness()**: binary = `shutil.which(self.binary or "omp")`, else `"omp not found: install it or set CONSTELLATION_OMP_BIN."`. `list_models` empty or raising → `"omp has no usable model: run \`omp\` on the host and sign in with /login."`. Cache only a successful result, 60 s. ok message `"omp is ready"`.

**run()**:
1. Not ready → `RunResult(ok=False, error_code="harness_not_ready")`; `resume` without `session_id` → `ValueError` (as claude-code). `session_id = request.session_id or str(uuid.uuid4())`.
2. Dirs (0700): `<data_dir>/omp/sessions` and `<data_dir>/omp/work` (stable empty cwd so resume never sees a moved directory); per-run temp dir holds `overlay.json`.
3. **Tool bridge** (in the run's own task, `contextlib.AsyncExitStack`): for each `request.mcp_servers` entry whose key has at least one name in `allowed_tools` with prefix `mcp__<key>__`: `open_session(config, {})`, `list_tools()`, keep only tools whose `mcp__<key>__<tool>` is in `allowed_tools` (this is the allowlist; `disallowed_tools` and unclassified tools are never registered). Host name = `re.sub(r"[^A-Za-z0-9_-]", "_", f"{key}__{tool}")[:64]`; keep a dict host name → (full `mcp__` name, session, tool); duplicate host name: skip the later one. Definition: `{name,label:name,description,parameters:t.input_schema,loadMode:"essential"}`. A server that fails to connect (`Exception`/`BaseExceptionGroup`, incl. `NeedsLogin`): if it is `constellation`, return `harness_failed`; otherwise skip and remember its key.
4. **Skill tool**: when `plugin_dirs` yields skills, register `Skill` `{skill: string}`; keys `"<manifest.name>:<skill.name>"` plus bare skill name when unique; returns the SKILL.md text; unknown name → error listing available names. Events use name `"Skill"`, so prompts from `vendors/skill_stack.py` work unchanged.
5. System prompt = `request.system_prompt`, plus (if MCP tools registered) `"\n\nTool names written as mcp__<server>__<tool> are available to you as <server>__<tool>."`, plus (if any skipped) `"\n\nThese tool servers could not be reached in this run: a, b."`, plus a trailing `"\n"` (forces literal, not file path).
6. Model: `request.model` if set; else role = `settings.run_roles.get(purpose) or DEFAULT_RUN_ROLES.get(purpose,"default")`; if role in `effective_roles(global_config)` pass `--model @<role>`, else omit `--model`. Run `global_config` via `asyncio.to_thread`.
7. argv: `--mode rpc --no-ui --no-tools --no-context-files --no-rules --no-skills --no-extensions --no-lsp --no-pty --session-dir <sessions> --session-id <sid> --config <overlay> [--model m] --system-prompt <text>`. Env `child_env()`, cwd `work`. A missing session on resume starts a new one under that id (no error path needed).
8. After `ready`, send `set_host_tools` (id `tools`), `{"id":"filter","type":"set_event_filter","events":["message_update","message_end"],"messageUpdates":"delta"}`, then `{"id":"prompt","type":"prompt","message": "Message:\n" + neutralize(request.prompt)}`.
   - `neutralize(s) = s.replace("@","@\u200b").replace("^","^\u200b")` (blocks file attach and `^model` mention; the prefix blocks `/` and `!` commands). `clean(s) = s.replace("\u200b","")` on every string coming from the model: deltas, text, final output, tool arguments (recursive).
9. Read loop:
   - response with `success:false`, or prompt response with `data.agentInvoked:false` → `harness_failed` with the error.
   - `text_delta` → `RunEvent("text_delta")`.
   - assistant `message_end`: `turns += 1`, `cost += usage.cost.total`; emit `text` per text block; keep last `stopReason`. If `stopReason=="toolUse"` and (`turns >= max_turns`, or budget set and `cost > budget`) → send `{"id":"abort","type":"abort"}`, record cap `max_turns`/`max_budget`. `budget = min` of non-None `request.max_budget_usd`, `settings.max_cost_usd`.
   - `host_tool_call`: one asyncio task each: emit `tool_use {id:toolCallId, name:<full mcp__ name>|"Skill", input}`; call `session.call_tool(tool, args)`; text = joined content text, cut to 100_000 chars (keeps frames under omp's 1 MiB limit); emit `tool_result {tool_use_id, is_error, text: scrub(tool_result_text(text))}` (4000-char cut applies to the event only); write `host_tool_result`. Exceptions → `isError:true` with `scrub(f"{type}: {exc}")[:500]`.
   - `host_tool_cancel` → cancel the task for `targetId`.
   - `prompt_result` id `prompt` → finish. EOF before it → `harness_failed` `"omp exited with code N: <stderr tail>"`.
10. Result: output = last assistant text whose `stopReason != "toolUse"`, else all text blocks joined by `\n`. Cap recorded → `error_code="capped"`, `error="capped: <which>"`. `status=="error"`: `error.code=="cost_cap"` → `capped`, else `model_error` with scrubbed `error.message`. Emit `result {subtype:"success"|"error"|"capped",is_error,turns,cost_usd,text,session_id}`. Always return `session_id=sid`, `turns`, `cost_usd`.
11. `finally` (also on `CancelledError` = Stop): cancel tool tasks, close stdin, wait 10 s else kill (kill immediately when cancelled), close MCP sessions, delete temp dir.

### 4. Selection, default, host config
- `harness/select.py`: `MODES = ("omp","claude-code","claude-sdk")`, default `"omp"`; `omp` → `OmpRuntime(binary=env.get("CONSTELLATION_OMP_BIN") or None, settings=OmpSettingsStore(data_dir(env)))`; error text `"CONSTELLATION_HARNESS must be omp, claude-code or claude-sdk, got ..."`; update module docstring and `base.py` docstring.
- `dev/serve.sh` env template and `.env.example`: `CONSTELLATION_HARNESS=omp` (document `claude-code`/`claude-sdk` as alternatives; add `CONSTELLATION_OMP_BIN`). `docker-compose.yml` stays `claude-sdk` (image has no omp).
- `tests/harness/test_select.py`: default is `OmpRuntime`; `claude-code` explicit; `CLAUDE_BIN` test sets the mode; new error text.

### 5. Deprecate loops (off by default; code, tables kept)
- `config.py`: `loops_enabled()` true when `CONSTELLATION_LOOPS` in `{"1","true","yes","on"}`. Docstring of `loops/__init__.py`: "Deprecated: off unless CONSTELLATION_LOOPS=1."
- `api/app.py`: `services.loops = LoopStore(url)` and `_schedule_loops(...)` only when enabled; skip the `loops` router in the `discover_routers()` loop when disabled; `templates.env.globals["loops_enabled"]`.
- `tools/catalog.py`: include `loop_tools.TOOLS` only when enabled.
- `chat/prompt.py`: move the "When they want something watched or done on a schedule…" bullet (incl. `propose_loop`/`list_loops` sentences) out of `PERSONA` into `LOOPS`; `system_prompt` appends it to the persona only when enabled.
- `chat/decisions.py::_apply`, kind `loop`: if `services.loops is None` return `False, {"error": "loops are deprecated and switched off on this server"}` (old pending cards).
- Nav in `ui/templates/base.html`: `/loops` entry only when `loops_enabled`.
- Tests: `tests/loops/conftest.py` (new or existing) and `tests/api/test_loops_api.py` get an autouse fixture setting `CONSTELLATION_LOOPS=1` before the app/services are built.
- The running instance has no loops (`GET /api/loops` = `[]`), so nothing stops running.

### 6. Settings API and page
- `api/routers/harness.py` (new):
  - `GET /api/harness` → `{mode, ready, message, editable}`; when runtime is `OmpRuntime` also `{settings, inherited:{model_roles,fallback_chains,default_thinking_level}, models:[{selector,name,thinking}], roles:ROLES, run_kinds:RUN_KINDS, default_run_roles}`. `omp` CLI failure → 502 with scrubbed message.
  - `PUT /api/harness/settings` body `OmpSettings` (replaces the stored file; omitted = inherit). 409 when not omp. 422 with a sentence when: unknown role/run kind; a selector not `provider/id[:level]` with `provider/id` in `models` and level in that model's `thinking` or `off`; bad `default_thinking_level`; `run_roles` value not in effective roles. Returns the GET body. (PUT forces a CORS preflight, so no cross-site writes.)
  - `GET /settings` → template `settings/index.html` with `active="/settings"`.
- UI: `ui/templates/settings/index.html` shell + `ui/static/settings/settings.js`, following `ui/templates/vendors/index.html` + `vendors.js` (page fills from the API) and existing classes in `ui/static/css/app.css`. Controls: per role a model `<select>` and thinking `<select>`, first option "Inherit from omp (<value or 'not set'>)"; per role up to 3 fallback selects; default thinking level; per run kind a role select; cost cap per run (USD, empty = the agent's own cap); Save button; status line showing harness mode/readiness. Non-omp mode: status line plus "These settings apply to the omp harness", no form. Build DOM with `textContent`, never HTML strings with server values.
- Nav: add `("/settings","Settings")` to `base.html` main nav (takes the Loops slot).
- Concurrency (`task.maxConcurrency`) is intentionally not offered: no subagents, so it has no effect.

### 7. Switch this host (ask the user before doing it)
After verification, with explicit approval: set `CONSTELLATION_HARNESS=omp` in `~/.config/constellation/constellation.env` (currently `claude-code`) and `systemctl --user restart constellation`. Existing chats keep their messages but the model starts a fresh session on their next turn.

## Critical files & anchors
- `constellation/harness/claude_code.py` — process lifecycle and `RunResult` conventions to mirror.
- `constellation/harness/scripted.py` — event order/shape consumers expect.
- `constellation/chat/runner.py::_TurnStream` and `constellation/loops/runner.py::_agent_run` — rely on `mcp__constellation__` names in `tool_use` and on `tool_use_id` pairing.
- `constellation/vendors/inspect.py::open_session` — MCP client to reuse; same-task enter/exit.
- `constellation/api/app.py` — router discovery and loop wiring.

## Verification
From the repo root, venv `.venv`; `dev/run-tests.sh` starts its own test Postgres.
1. New `tests/harness/fake_omp.py` (like `fake_claude.py`): answers `models --json` and `config list --scope global --json` from env vars; in rpc mode records argv, env keys, registered tools and prompt, then plays a scripted frame list, including `host_tool_call`, and records the `host_tool_result`.
2. New `tests/harness/test_omp.py` using it and the real stdio server `[sys.executable,"-m","constellation.vendors.local_server","webhook","markdown"]` (`DOCS_ROOT` = tmp dir):
   - only `markdown_read` allowed → registered tools are exactly `local__markdown_read`; `webhook_send` absent; a call returns file text; events show name `mcp__local__markdown_read` with matching `tool_use_id`.
   - prompt `"/session see @/etc/hostname ^opus"` → sent message starts `Message:\n` and every `@`/`^` is followed by U+200B; U+200B in model-sent tool args is stripped.
   - no `CONSTELLATION_*`/`DATABASE_URL` in the child env; `--system-prompt` value ends with newline; no token in argv.
   - `max_turns=1` with a `toolUse` turn → `abort` sent, `error_code="capped"`; same for budget via `settings.max_cost_usd`.
   - `prompt_result` error → `model_error`; early exit → `harness_failed`; cancelling the run kills the process.
   - resume passes the same `--session-id`; purpose `onboarding` → `--model @task`; unset role → no `--model`; fake with zero models → `harness_not_ready`.
   - `Skill` returns SKILL.md for a plugin dir `constellation/vendors/library/webhook`.
3. New `tests/api/test_harness_settings_api.py` (fake omp): save then GET round-trips; unknown selector → 422 and file unchanged; non-omp runtime → 409; `/settings` renders with nav link.
4. Loops off (env unset): `/loops` 404, no nav link, `tools_for(chat context)` has no `propose_loop`, system prompt lacks "propose_loop", accepting a pre-existing loop proposal ends `failed`.
5. `dev/run-tests.sh tests/harness tests/api tests/loops tests/chat tests/tools tests/ui tests/onboarding tests/e2e -q -rs`.
6. Live (costs a few haiku calls), new `tests/harness/test_omp_live.py` marked `live`, `CONSTELLATION_LIVE=1`: (a) turn 1 "remember the word kiwi", turn 2 same `session_id` `resume=True` asks for it → reply contains `kiwi`; (b) a temp file with a marker, prompt `see "@<file>"` with no tools → reply and session file contain no marker.
7. `CONSTELLATION_HARNESS=omp .venv/bin/python -m constellation.harness.select --smoke` → `ok <uuid>`.
8. Manual UI: run the app on a spare port against the test DB with a temp `CONSTELLATION_DATA_DIR`, open `/settings` in a browser at desktop and phone width, set chat role model, save, send a chat message that uses a graph tool; confirm the reply streams, the tool chip shows, and `omp config get modelRoles` is unchanged.

## Assumptions & contingencies
- omp appends its own coding-oriented footer to any custom system prompt; accepted. If chat replies show it (talking about verifying code), switch `--system-prompt` to `--system-prompt-template` with a template file containing only the run's prompt (wrapped in `{% raw %}`).
- Fact sources keep the label `model:claude:<how>`; change only if the user points a role at a non-Anthropic model and wants it shown.
- `claude-code`/`claude-sdk` are left as they are; whether the Claude CLI also expands `@path` from chat text is unverified and worth checking separately (tell the user).
- If a future omp rejects any flag or frame above, the run must fail as `harness_failed` with the stderr tail; recovery is `CONSTELLATION_HARNESS=claude-code`.
