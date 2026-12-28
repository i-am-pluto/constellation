"""What Constellation asks an agent runtime to do, and what it gets back."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, Field


# An MCP server, as in .mcp.json: {"type": "http", "url": ..., "headers": {...}} or
# {"type": "stdio", "command": ..., "args": [...], "env": {...}}.
McpServerConfig = dict[str, Any]


class ToolRef(NamedTuple):
    """One tool, independent of how a harness spells it. `server` is "" for the harness's own tools."""

    server: str
    tool: str

    def __str__(self) -> str:
        return f"{self.server}/{self.tool}" if self.server else self.tool


class RunRequest(BaseModel):
    """One agent run: the prompt, the session to continue, and exactly what the agent may use."""

    system_prompt: str
    prompt: str
    session_id: str | None = None  # None: start a new session (the runtime picks an id)
    resume: bool = False  # True: continue `session_id`, keeping the earlier conversation
    mcp_servers: dict[str, McpServerConfig] = Field(default_factory=dict)
    skill_dirs: list[Path] = Field(default_factory=list)  # folders whose SKILL.md files the agent may load
    allowed_tools: list[ToolRef] = Field(default_factory=list)  # may be called without asking
    blocked_tools: list[ToolRef] = Field(default_factory=list)  # hidden from the agent entirely (vendor writes)
    model: str | None = None
    max_turns: int = 30
    max_budget_usd: float | None = None


EventKind = Literal["text_delta", "text", "tool_use", "tool_result", "result", "error"]


class RunEvent(BaseModel):
    """Progress of a run, streamed while it happens.

    text_delta {text}: a piece of the reply as it is written. text {text}: a finished block of reply text.
    tool_use {id, server, tool, input}. tool_result {tool_use_id, is_error, text}. result {subtype, is_error, turns,
    cost_usd, text, session_id}. error {code, message}.
    """

    kind: EventKind
    data: dict[str, Any] = Field(default_factory=dict)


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
    # harness_not_ready | harness_failed | capped | model_error | session_missing (the session to resume is
    # gone); None when ok
    error_code: str | None = None


Provider = Literal["gateway", "anthropic", "bedrock", "vertex"]


@dataclass(frozen=True)
class ModelAccess:
    """The outcome of the check: whether a model can be reached, through which provider, and what is missing."""

    ok: bool
    provider: Provider | None
    missing: list[str] = field(default_factory=list)
    message: str = ""
    _env: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    def sdk_env(self) -> dict[str, str]:
        """Exactly the env for ClaudeAgentOptions(env=...). Contains secrets: never log it."""
        return dict(self._env)
