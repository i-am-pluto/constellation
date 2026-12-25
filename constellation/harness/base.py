"""The harness interface: what Constellation asks an agent runtime to do, and what it gets back.

Two runtimes implement `HarnessRuntime`: `ClaudeCodeRuntime` (the `claude` CLI with its own login) and
`ToolRegistrySDKRuntime` (claude-agent-sdk with API credentials). Both receive a `RunRequest` that already says
everything a run may use (MCP servers, vendor plugin directories, which tools are allowed) and both report
progress as the same `RunEvent`s, so the chat and onboarding code never care which one is running.

"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


# Claude's MCP server config: {"type": "http", "url": ..., "headers": {...}} or
# {"type": "stdio", "command": ..., "args": [...], "env": {...}}.
McpServerConfig = dict[str, Any]


class RunRequest(BaseModel):
    """One agent run: the prompt, the session to continue, and exactly what the agent may use."""

    system_prompt: str
    prompt: str
    session_id: str | None = None  # None: start a new session (the runtime picks an id)
    resume: bool = False  # True: continue `session_id`, keeping the earlier conversation
    mcp_servers: dict[str, McpServerConfig] = Field(default_factory=dict)
    plugin_dirs: list[Path] = Field(default_factory=list)  # vendor plugins whose skills the agent may load
    allowed_tools: list[str] = Field(default_factory=list)  # e.g. "mcp__constellation__search_graph"
    disallowed_tools: list[str] = Field(default_factory=list)  # hidden from the agent entirely (vendor writes)
    model: str | None = None
    max_turns: int = 30
    max_budget_usd: float | None = None


EventKind = Literal["text_delta", "text", "tool_use", "tool_result", "result", "error"]


class RunEvent(BaseModel):
    """Progress of a run, streamed while it happens.

    text_delta {text}: a piece of the reply as it is written. text {text}: a finished block of reply text.
    tool_use {id, name, input}. tool_result {tool_use_id, is_error, text}. result {subtype, is_error, turns,
    cost_usd, text, session_id}. error {code, message}.
    """

    kind: EventKind
    data: dict[str, Any] = Field(default_factory=dict)


EventCallback = Callable[[RunEvent], Awaitable[None]]


class Readiness(BaseModel):
    """Whether a runtime can run right now, and if not, one sentence on how to fix it."""

    ok: bool
    mode: str
    message: str


class RunResult(BaseModel):
    ok: bool
    output: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    turns: int = 0
    cost_usd: float | None = None
    error: str | None = None
    session_id: str | None = None
    # harness_not_ready | harness_failed | capped | model_error; None when ok
    error_code: str | None = None


class HarnessRuntime(Protocol):
    name: str

    def readiness(self) -> Readiness: ...

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult: ...




def write_mcp_config(directory: str, servers: dict[str, Any]) -> str:
    """Write the MCP servers (their auth headers included) to a new 0600 file in `directory`; return its path.
    A file keeps the headers off the CLI's argv, where any local user could read them."""
    import json
    import os
    path = os.path.join(directory, ".mcp-config.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"mcpServers": servers}, f)
    return path
