"""The claude-code runtime: drives the `claude` CLI in print mode and maps its stream-json output to RunEvents.

A fake CLI (fake_claude.py) replays a stream recorded once from the real CLI (fixtures/claude_stream.jsonl:
one MCP tool call to `echo`, then the reply "done").
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from constellation.agent.harness.models import RunEvent, RunRequest, ToolRef
from constellation.agent.harness.claude_code import ClaudeCodeRuntime

HERE = Path(__file__).parent
FAKE = HERE / "fake_claude.py"
STREAM = HERE / "fixtures" / "claude_stream.jsonl"
SESSION = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    record = tmp_path / "record.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv("FAKE_CLAUDE_LOGGED_IN", "1")
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(STREAM))
    monkeypatch.delenv("FAKE_CLAUDE_EXIT", raising=False)
    monkeypatch.delenv("FAKE_CLAUDE_STDERR", raising=False)
    runtime = ClaudeCodeRuntime(binary=str(FAKE))
    runtime.recorded = lambda: json.loads(record.read_text())  # type: ignore[attr-defined]
    return runtime


def request(**overrides) -> RunRequest:
    base = dict(system_prompt="You are a test agent.", prompt="say done",
                mcp_servers={"echo": {"type": "http", "url": "http://127.0.0.1:1/mcp",
                                      "headers": {"Authorization": "Bearer secret-token"}}},
                skill_dirs=[Path("/plugins/notion")], allowed_tools=[ToolRef("echo", "echo")],
                blocked_tools=[ToolRef("echo", "shout")], model="haiku", max_turns=4, max_budget_usd=0.5)
    return RunRequest(**{**base, **overrides})


def run(runtime, req, events=None):
    async def collect(ev: RunEvent) -> None:
        events.append(ev)
    return asyncio.run(runtime.run(req, collect if events is not None else None))


def test_argv_exact(fake):
    run(fake, request(session_id=SESSION))
    argv = fake.recorded()["argv"]
    config_path = argv[argv.index("--mcp-config") + 1]
    assert argv == ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                    "--setting-sources", "project,local", "--strict-mcp-config", "--tools", "Skill",
                    "--mcp-config", config_path, "--allowedTools", "mcp__echo__echo,Skill",
                    "--disallowedTools", "mcp__echo__shout", "--plugin-dir", "/plugins/notion",
                    "--model", "haiku", "--max-turns", "4", "--max-budget-usd", "0.5",
                    "--system-prompt", "You are a test agent.", "--session-id", SESSION]


def test_prompt_on_stdin_headers_only_in_private_config_file(fake):
    run(fake, request())
    rec = fake.recorded()
    assert rec["stdin"] == "say done"
    assert "secret-token" not in " ".join(rec["argv"])
    assert rec["mcp_config"]["mcpServers"]["echo"]["headers"]["Authorization"] == "Bearer secret-token"
    assert rec["mcp_config_mode"] == "0o600"
    config_path = rec["argv"][rec["argv"].index("--mcp-config") + 1]
    assert not os.path.exists(config_path)  # removed after the run
    assert not os.path.exists(rec["cwd"])  # the empty working directory is removed too


def test_stream_maps_deltas_tools_result_and_session_id(fake):
    events: list[RunEvent] = []
    result = run(fake, request(), events)
    kinds = [e.kind for e in events]
    assert kinds.index("tool_use") < kinds.index("tool_result") < kinds.index("text_delta") < kinds.index("result")
    tool_use = next(e for e in events if e.kind == "tool_use")
    assert (tool_use.data["server"], tool_use.data["tool"]) == ("echo", "echo")
    assert tool_use.data["input"] == {"text": "hi"}
    tool_result = next(e for e in events if e.kind == "tool_result")
    assert tool_result.data["is_error"] is False and "hi" in tool_result.data["text"]
    assert "".join(e.data["text"] for e in events if e.kind == "text_delta") == "done"
    assert result.ok and result.output == "done" and result.session_id == SESSION
    assert result.turns == 2 and result.cost_usd and result.cost_usd > 0


def test_resume_used_when_asked(fake):
    run(fake, request(session_id=SESSION, resume=True))
    argv = fake.recorded()["argv"]
    assert argv[-2:] == ["--resume", SESSION] and "--session-id" not in argv


def test_new_session_gets_an_id(fake):
    run(fake, request())
    argv = fake.recorded()["argv"]
    assert argv[-2] == "--session-id" and len(argv[-1]) == 36


def test_missing_binary_readiness():
    ready = ClaudeCodeRuntime(binary="/nonexistent/claude").readiness()
    assert not ready.ok and ready.mode == "claude-code"
    assert ready.message == "Claude Code CLI not found: install it or set CONSTELLATION_CLAUDE_BIN."


def test_logged_out_readiness(monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_LOGGED_IN", "0")
    ready = ClaudeCodeRuntime(binary=str(FAKE)).readiness()
    assert not ready.ok and ready.message == 'Claude Code is not logged in: run "claude auth login" on the host.'
    monkeypatch.setenv("FAKE_CLAUDE_LOGGED_IN", "1")
    assert ClaudeCodeRuntime(binary=str(FAKE)).readiness().ok


def test_not_ready_run_returns_error_without_spawning(monkeypatch):
    result = asyncio.run(ClaudeCodeRuntime(binary="/nonexistent/claude").run(request()))
    assert not result.ok and result.error_code == "harness_not_ready" and "not found" in result.error


def test_nonzero_exit_reports_stderr_tail_without_env(fake, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", "")
    monkeypatch.setenv("FAKE_CLAUDE_EXIT", "2")
    fake_key = "sk-" + "ant-api03-abcdefghijklmnopqrstuvwxyz0123"  # assembled so the repo secret scan skips it
    monkeypatch.setenv("FAKE_CLAUDE_STDERR", f"boom: token {fake_key}\n")
    result = run(fake, request())
    assert not result.ok and result.error_code == "harness_failed"
    assert "exited with code 2" in result.error and "boom" in result.error
    assert "abcdefghijklmnop" not in result.error  # scrubbed


def test_cli_does_not_inherit_server_secrets(fake, monkeypatch):
    """The CLI starts vendor servers and plugin hooks: they must not get the encryption key or the database URL."""
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "fernet-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@h/db")
    run(fake, request())
    assert fake.recorded()["env_keys"] == []
