"""Vendor-neutral client for remote MCP servers over HTTP, using the login Claude Code already holds.

The stored OAuth access token is read at call time from Claude Code's credential file
(env CONSTELLATION_MCP_CREDENTIALS, default ~/.claude/.credentials.json, key ``mcpOAuth``,
entries named ``plugin:<plugin>:<server>|<hash>``; the entry with the latest ``expiresAt``
whose name starts with ``server_key_prefix`` wins). The token is never cached, copied, logged
or refreshed (refreshing would sign the user out of Claude Code). An expired or rejected token
raises ``Unavailable`` with a hint to re-authenticate in Claude Code.

Container use: the human mounts the credential file read-only into the container and points
CONSTELLATION_MCP_CREDENTIALS at it. When it is absent, ``Unavailable('no stored login ...')``.

Calls are JSON-RPC over HTTP POST (``initialize``, ``notifications/initialized``, ``tools/call``);
replies are JSON or SSE ``data:`` lines; ``Mcp-Session-Id`` is echoed when the server issues one.
HTTP 429 is retried (Retry-After honoured, at most 4 tries, at most 2 calls in flight).
Error messages never include headers or request bodies.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CREDENTIALS_ENV = "CONSTELLATION_MCP_CREDENTIALS"
DEFAULT_CREDENTIALS = "~/.claude/.credentials.json"
MAX_TRIES = 4
_INFLIGHT = threading.BoundedSemaphore(2)
_REAUTH = "re-authenticate in Claude Code"


class Unavailable(RuntimeError):
    """The remote MCP server cannot be used right now (no login, expired login, rejected, down)."""


class McpRemote:
    def __init__(self, server_key_prefix: str, url: str | None = None,
                 credentials_path: str | os.PathLike[str] | None = None,
                 allowed_tools: frozenset[str] | set[str] = frozenset(), timeout: float = 30.0):
        self.server_key_prefix = server_key_prefix
        self.url = url
        self._path = credentials_path
        self.allowed_tools = frozenset(allowed_tools)
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"McpRemote(prefix={self.server_key_prefix!r}, url={self.url!r})"

    # -- credentials -------------------------------------------------------
    def _credentials_file(self) -> Path:
        return Path(self._path or os.environ.get(CREDENTIALS_ENV) or DEFAULT_CREDENTIALS).expanduser()

    def _login(self) -> tuple[str, str]:
        """Return (token, server_url), read fresh from the file each call."""
        path = self._credentials_file()
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            raise Unavailable(f"no stored login for {self.server_key_prefix}: credential file not found; "
                              f"{_REAUTH} or mount it read-only") from None
        except (OSError, ValueError):
            raise Unavailable("no stored login: credential file unreadable") from None
        entries = data.get("mcpOAuth") if isinstance(data, dict) else None
        cands = [e for k, e in (entries or {}).items()
                 if isinstance(e, dict) and k.startswith(self.server_key_prefix) and e.get("accessToken")]
        if not cands:
            raise Unavailable(f"no stored login for {self.server_key_prefix}; {_REAUTH}")
        e = max(cands, key=lambda x: x.get("expiresAt") or 0)
        exp = e.get("expiresAt")
        if exp is not None and exp / 1000.0 <= time.time():
            raise Unavailable(f"stored login for {self.server_key_prefix} has expired; {_REAUTH}")
        url = self.url or e.get("serverUrl")
        if not url:
            raise Unavailable(f"no server url for {self.server_key_prefix}")
        return e["accessToken"], url

    # -- transport ---------------------------------------------------------
    def _post(self, url: str, token: str, body: dict[str, Any], session: str | None) -> tuple[Any, str | None]:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if session:
            headers["Mcp-Session-Id"] = session
        data = json.dumps(body).encode()
        for attempt in range(MAX_TRIES):
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with _INFLIGHT, urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read().decode("utf-8", "replace")
                    ctype = r.headers.get("Content-Type", "")
                    sid = r.headers.get("Mcp-Session-Id") or session
                return self._parse(raw, ctype, body.get("id")), sid
            except urllib.error.HTTPError as e:
                code = e.code
                retry_after = e.headers.get("Retry-After") if e.headers else None
                e.close()
                if code == 429 and attempt < MAX_TRIES - 1:
                    try:
                        delay = float(retry_after) if retry_after else 0.5 * 2 ** attempt
                    except ValueError:
                        delay = 0.5 * 2 ** attempt
                    time.sleep(min(delay, 30))
                    continue
                if code in (401, 403):
                    raise Unavailable(f"login rejected (HTTP {code}); {_REAUTH}") from None
                raise Unavailable(f"remote MCP server returned HTTP {code}") from None
            except (urllib.error.URLError, OSError, TimeoutError):
                raise Unavailable("remote MCP server unreachable") from None
        raise Unavailable("remote MCP server rate limited (HTTP 429)")

    @staticmethod
    def _parse(raw: str, ctype: str, rid: Any) -> Any:
        if not raw.strip():
            return None
        msgs: list[Any] = []
        if "text/event-stream" in ctype or raw.lstrip().startswith(("data:", "event:", "id:")):
            for line in raw.splitlines():
                if line.startswith("data:") and line[5:].strip():
                    try:
                        msgs.append(json.loads(line[5:].strip()))
                    except ValueError:
                        continue
        else:
            try:
                msgs.append(json.loads(raw))
            except ValueError:
                raise Unavailable("remote MCP server sent an unparseable reply") from None
        for m in msgs:
            if isinstance(m, dict) and (rid is None or m.get("id") == rid):
                return m
        return msgs[-1] if msgs else None

    def call(self, tool: str, args: dict[str, Any] | None = None) -> list[Any]:
        if tool not in self.allowed_tools:
            raise PermissionError(f"tool {tool!r} is not in the read-only allowlist")
        token, url = self._login()
        init, sid = self._post(url, token, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "constellation", "version": "1"}}}, None)
        if isinstance(init, dict) and init.get("error"):
            raise Unavailable("remote MCP initialize failed")
        self._post(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        reply, _ = self._post(url, token, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": tool, "arguments": args or {}}}, sid)
        if not isinstance(reply, dict):
            raise Unavailable("remote MCP server sent no reply")
        if reply.get("error"):
            msg = str(reply["error"].get("message", "error"))[:200] if isinstance(reply["error"], dict) else "error"
            raise Unavailable(f"remote MCP error: {msg}")
        result = reply.get("result") or {}
        content = result.get("content", [])
        if result.get("isError"):
            text = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))[:200]
            raise Unavailable(f"remote MCP tool error: {text}")
        return content
