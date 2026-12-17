"""Slack communication plugin on the remote MCP server, using the login Claude Code already holds.

Transport and credentials live in `constellation.connectors.mcp_remote.McpRemote`. Reads use a read-only
allowlist; `send` uses a separate client allowed only `slack_send_message` and needs `confirm=True`.
Scope (edge props) carries `channel` (id) and optionally `thread` (parent ts). Reading is a private source;
the harness gates it (PrivacyGate), not this plugin.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, ClassVar, Protocol

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.communication.interface import Communication
from constellation.connectors.categories.task_tracking.interface import ConfirmationRequired
from constellation.connectors.mcp_remote import McpRemote

SERVER_KEY_PREFIX = "plugin:slack:slack|"
SERVER_URL = "https://mcp.slack.com/mcp"
READ_TOOLS = frozenset({"slack_read_channel", "slack_read_thread", "slack_search_channels",
                        "slack_search_public", "slack_search_public_and_private"})
WRITE_TOOLS = frozenset({"slack_send_message"})


class _Client(Protocol):
    def call(self, tool: str, args: dict[str, Any] | None = None) -> list[Any]: ...


def _decode(content: list[Any]) -> Any:
    text = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    try:
        return json.loads(text)
    except ValueError:
        return text


class SlackPlugin(SubtypePlugin, Communication):
    category: ClassVar[str] = "communication"
    subtype: ClassVar[str] = "slack"
    config_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"endpoint_ref": {"type": "string",
                                        "description": "label only; auth is Claude Code's stored MCP login"}},
        "required": ["endpoint_ref"],
        "scope": {"channel": "channel id (C...)", "thread": "optional thread ts"},
    }

    def __init__(self, endpoint_ref: str, client: _Client | None = None,
                 write_client: _Client | None = None) -> None:
        super().__init__(endpoint_ref)
        self._client = client or McpRemote(SERVER_KEY_PREFIX, SERVER_URL, allowed_tools=READ_TOOLS)
        self._write_client = write_client or McpRemote(SERVER_KEY_PREFIX, SERVER_URL, allowed_tools=WRITE_TOOLS)

    def _tool(self, tool: str, args: dict[str, Any]) -> Any:
        return _decode(self._client.call(tool, args))

    def verify(self) -> dict[str, Any]:
        """Check the login by a minimal channel search. Never raises; never returns message content."""
        try:
            self._client.call("slack_search_channels", {"query": "general"})
            return {"ok": True, "detail": {"server": "slack-mcp"}}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": str(exc)[:300]}

    def send(self, scope: Scope, message: str, thread: str | None = None, *, confirm: bool = False) -> dict[str, Any]:
        if confirm is not True:
            raise ConfirmationRequired("send posts a message; pass confirm=True after explicit user approval")
        args: dict[str, Any] = {"channel_id": scope["channel"], "message": message}
        ts = thread or scope.get("thread")
        if ts:
            args["thread_ts"] = ts
        res = _decode(self._write_client.call("slack_send_message", args))
        return {"channel": scope["channel"], "thread": ts, "response": res}

    def read(self, scope: Scope, since: datetime | None = None, limit: int = 100) -> list[dict[str, Any]]:
        thread = scope.get("thread")
        if thread:
            res = self._tool("slack_read_thread", {"channel_id": scope["channel"], "message_ts": thread, "limit": limit})
        else:
            args: dict[str, Any] = {"channel_id": scope["channel"], "limit": limit}
            if since:
                args["oldest"] = f"{since.timestamp():.6f}"
            res = self._tool("slack_read_channel", args)
        msgs = res.get("messages") if isinstance(res, dict) else res if isinstance(res, list) else None
        if msgs is None:  # text rendering: keep it whole rather than guess a structure
            return [{"text": res}] if res else []
        return [{"ts": m.get("ts"), "user": m.get("user"), "text": m.get("text", ""),
                 "thread_ts": m.get("thread_ts")} for m in msgs if isinstance(m, dict)]

    def raw(self, request: dict[str, Any]) -> Any:
        """{"tool": "slack_search_public", "args": {...}}; read-only tools only (sending goes through `send`)."""
        return self._tool(request["tool"], request.get("args") or {})
