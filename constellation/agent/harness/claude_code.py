"""ClaudeCodeRuntime: runs the agent in the `claude` CLI (Claude Code) with the CLI's own login.

Each run is one `claude -p` process. It is isolated from the person's own Claude Code setup:

- `--setting-sources project,local` in an empty temporary working directory: no user settings, hooks, memory
  or plugins are picked up.
- `--strict-mcp-config` with a generated config file: only the MCP servers in the RunRequest exist. The file
  holds auth headers, so it is created 0600, never put on the command line, and deleted after the run.
- `--tools Skill`: every built-in tool (shell, file edits, web) is off. `Skill` stays so the agent can load
  the skills of the vendor plugins passed with `--plugin-dir`.
- `--allowedTools` approves the listed tools; `--disallowedTools` hides vendor write tools completely, so the
  agent has to propose writes instead of making them.

The prompt goes on stdin. Output is stream-json, mapped to RunEvents by StreamMapper.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
import uuid

from constellation.shared.redaction import scrub
from constellation.shared.config import child_env
from constellation.agent.harness.ports import EventCallback
from constellation.agent.harness.models import Readiness, RunRequest, RunResult
from constellation.agent.harness.mcp_config import write_mcp_config
from constellation.agent.harness.stream import StreamMapper, mark_session_missing, mcp_name

MODE = "claude-code"
NOT_FOUND = "Claude Code CLI not found: install it or set CONSTELLATION_CLAUDE_BIN."
NOT_LOGGED_IN = 'Claude Code is not logged in: run "claude auth login" on the host.'
STDERR_TAIL_CHARS = 500
# The CLI refuses to start inside another Claude Code session when this is set; Constellation's runs are separate.
NESTED_SESSION_VAR = "CLAUDECODE"


class ClaudeCodeRuntime:
    name = MODE
    model_label = "claude"
    blocks_tools = True

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or "claude"

    # ------------------------------------------------------------------ readiness

    def _resolved_binary(self) -> str | None:
        return shutil.which(self.binary)

    def readiness(self) -> Readiness:
        binary = self._resolved_binary()
        if binary is None:
            return Readiness(ok=False, mode=MODE, message=NOT_FOUND)
        try:
            out = subprocess.run([binary, "auth", "status", "--json"], capture_output=True, text=True, timeout=20,
                                 env=self._env())
            logged_in = bool(json.loads(out.stdout or "{}").get("loggedIn"))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            logged_in = False
        if not logged_in:
            return Readiness(ok=False, mode=MODE, message=NOT_LOGGED_IN)
        return Readiness(ok=True, mode=MODE, message="Claude Code is logged in")

    # ------------------------------------------------------------------ command line

    def argv(self, request: RunRequest, mcp_config_path: str, session_id: str) -> list[str]:
        """The full command line, without the binary. Exposed for tests and for debugging a run by hand."""
        args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--setting-sources", "project,local", "--strict-mcp-config", "--tools", "Skill",
                "--mcp-config", mcp_config_path,
                "--allowedTools", ",".join([*map(mcp_name, request.allowed_tools), "Skill"])]
        if request.blocked_tools:
            args += ["--disallowedTools", ",".join(map(mcp_name, request.blocked_tools))]
        for skill_dir in request.skill_dirs:
            args += ["--plugin-dir", str(skill_dir)]
        if request.model:
            args += ["--model", request.model]
        args += ["--max-turns", str(request.max_turns)]
        if request.max_budget_usd is not None:
            args += ["--max-budget-usd", str(request.max_budget_usd)]
        args += ["--system-prompt", request.system_prompt]
        args += ["--resume" if request.resume else "--session-id", session_id]
        return args

    @staticmethod
    def _env() -> dict[str, str]:
        return {k: v for k, v in child_env().items() if k != NESTED_SESSION_VAR}

    # ------------------------------------------------------------------ run

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult:
        ready = self.readiness()
        if not ready.ok:
            return RunResult(ok=False, error=ready.message, error_code="harness_not_ready")
        if request.resume and not request.session_id:
            raise ValueError("resume needs a session_id")
        session_id = request.session_id or str(uuid.uuid4())
        workdir = tempfile.mkdtemp(prefix="constellation-run-")
        try:
            config_path = write_mcp_config(workdir, request.mcp_servers)
            # The config file sits in the working directory but the CLI ignores project files there:
            # only --mcp-config is read (--strict-mcp-config), and a dot-file is no CLAUDE.md.
            return await self._spawn(request, config_path, session_id, workdir, on_event)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def _spawn(self, request: RunRequest, config_path: str, session_id: str, workdir: str,
                     on_event: EventCallback | None) -> RunResult:
        binary = self._resolved_binary() or self.binary
        proc = await asyncio.create_subprocess_exec(
            binary, *self.argv(request, config_path, session_id), cwd=workdir, env=self._env(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024)  # one stream-json line can carry a large tool result
        try:
            return await self._drive(proc, request, session_id, on_event)
        finally:
            if proc.returncode is None:  # stopped or failed midway: do not leave the CLI running
                proc.kill()
                await proc.wait()

    async def _drive(self, proc: asyncio.subprocess.Process, request: RunRequest, session_id: str,
                     on_event: EventCallback | None) -> RunResult:
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(request.prompt.encode())
        await proc.stdin.drain()
        proc.stdin.close()
        stderr_task = asyncio.create_task(proc.stderr.read())
        mapper = StreamMapper()
        await _forward_events(proc.stdout, mapper, on_event)
        code = await proc.wait()
        stderr = (await stderr_task).decode("utf-8", "replace")
        return mark_session_missing(_outcome(mapper, code, stderr, session_id))


async def _forward_events(stdout: asyncio.StreamReader, mapper: StreamMapper,
                          on_event: EventCallback | None) -> None:
    async for raw in stdout:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue  # the CLI only prints JSON lines in this mode; anything else is noise
        for event in mapper.events(message):
            if on_event is not None:
                await on_event(event)


def _outcome(mapper: StreamMapper, code: int, stderr: str, session_id: str) -> RunResult:
    result = mapper.result()
    if code != 0 and result.ok is False and mapper.final is None:
        tail = scrub(stderr.strip()[-STDERR_TAIL_CHARS:])
        return RunResult(ok=False, error=f"claude exited with code {code}: {tail}", error_code="harness_failed",
                         session_id=mapper.session_id or session_id)
    if result.session_id is None:
        result.session_id = session_id
    return result
