"""The claude-sdk runtime: the same RunRequest through claude-agent-sdk, mapped to the same RunEvents."""

from __future__ import annotations

import asyncio
from pathlib import Path

import claude_agent_sdk as sdk
import pytest

from constellation.agent.harness.models import RunEvent, RunRequest, ToolRef
from constellation.agent.harness.claude_sdk import ClaudeSDKRuntime
from constellation.agent.harness.model_access import model_access

SESSION = "11111111-2222-3333-4444-555555555555"


def scripted_messages():
    yield sdk.SystemMessage(subtype="init", data={"session_id": SESSION})
    yield sdk.AssistantMessage(content=[sdk.ToolUseBlock(id="t1", name="mcp__echo__echo", input={"text": "hi"})],
                               model="haiku")
    yield sdk.UserMessage(content=[sdk.ToolResultBlock(tool_use_id="t1", content='{"result":"hi"}', is_error=False)])
    yield sdk.StreamEvent(uuid="u", session_id=SESSION, event={"type": "content_block_delta", "index": 0,
                                                              "delta": {"type": "text_delta", "text": "do"}})
    yield sdk.StreamEvent(uuid="u", session_id=SESSION, event={"type": "content_block_delta", "index": 0,
                                                              "delta": {"type": "text_delta", "text": "ne"}})
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="done")], model="haiku")
    yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2,
                            session_id=SESSION, total_cost_usd=0.01, result="done")


@pytest.fixture
def captured(monkeypatch):
    seen = {}

    async def fake_query(*, prompt, options):
        seen["prompt"], seen["options"] = prompt, options
        for m in scripted_messages():
            yield m

    monkeypatch.setattr("constellation.agent.harness.claude_sdk.query", fake_query)
    return seen


def request(**overrides) -> RunRequest:
    base = dict(system_prompt="sys", prompt="say done",
                mcp_servers={"echo": {"type": "http", "url": "http://x/mcp", "headers": {"Authorization": "Bearer t"}}},
                skill_dirs=[Path("/plugins/notion")], allowed_tools=[ToolRef("echo", "echo")],
                blocked_tools=[ToolRef("echo", "shout")], max_turns=4)
    return RunRequest(**{**base, **overrides})


def test_sdk_maps_same_events(captured):
    events: list[RunEvent] = []

    async def collect(ev):
        events.append(ev)

    runtime = ClaudeSDKRuntime(access=lambda: model_access({"ANTHROPIC_API_KEY": "sk-test"}))
    result = asyncio.run(runtime.run(request(), collect))
    kinds = [e.kind for e in events]
    assert kinds.index("tool_use") < kinds.index("tool_result") < kinds.index("text_delta") < kinds.index("result")
    assert "".join(e.data["text"] for e in events if e.kind == "text_delta") == "done"
    assert result.ok and result.output == "done" and result.session_id == SESSION and result.turns == 2


def test_sdk_options(captured):
    runtime = ClaudeSDKRuntime(access=lambda: model_access({"ANTHROPIC_API_KEY": "sk-test"}))
    asyncio.run(runtime.run(request(session_id=SESSION, resume=True)))
    opts = captured["options"]
    assert opts.resume == SESSION and opts.include_partial_messages is True
    assert opts.tools == ["Skill"] and opts.allowed_tools == ["mcp__echo__echo", "Skill"]
    assert opts.disallowed_tools == ["mcp__echo__shout"] and opts.strict_mcp_config is True
    assert opts.setting_sources == ["project", "local"]
    assert opts.plugins == [{"type": "local", "path": "/plugins/notion"}]
    assert opts.env["ANTHROPIC_API_KEY"] == "sk-test"
    assert captured["prompt"] == "say done"


def test_sdk_not_ready_without_credentials(captured):
    runtime = ClaudeSDKRuntime(access=lambda: model_access({}))
    assert not runtime.readiness().ok
    result = asyncio.run(runtime.run(request()))
    assert not result.ok and result.error_code == "harness_not_ready" and "prompt" not in captured


def test_sdk_mcp_config_goes_in_a_private_file_not_argv(monkeypatch):
    """The SDK puts a dict of MCP servers on the CLI's argv; a path is passed through, so headers stay in a file."""
    import os
    import stat
    seen = {}

    async def fake_query(*, prompt, options):
        path = options.mcp_servers
        seen["path"], seen["mode"] = path, stat.S_IMODE(os.stat(path).st_mode)
        seen["text"] = Path(path).read_text()
        for m in scripted_messages():
            yield m

    monkeypatch.setattr("constellation.agent.harness.claude_sdk.query", fake_query)
    runtime = ClaudeSDKRuntime(access=lambda: model_access({"ANTHROPIC_API_KEY": "sk-test"}))
    asyncio.run(runtime.run(request()))
    assert isinstance(seen["path"], str) and seen["mode"] == 0o600 and "Bearer t" in seen["text"]
    assert not os.path.exists(seen["path"])


def test_sdk_hides_server_secrets_from_the_cli(captured, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "fernet-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@h/db")
    runtime = ClaudeSDKRuntime(access=lambda: model_access({"ANTHROPIC_API_KEY": "sk-test"}))
    asyncio.run(runtime.run(request()))
    env = captured["options"].env
    assert env["CONSTELLATION_SECRET_KEY"] == "" and env["DATABASE_URL"] == "" and env["ANTHROPIC_API_KEY"] == "sk-test"
