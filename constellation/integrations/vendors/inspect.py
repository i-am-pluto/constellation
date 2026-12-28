"""Inspecting a vendor: connect to each of its MCP servers, list the tools, and compare with what we knew.

A tool is `read` only when the server marks it `readOnlyHint: true`; anything else is `write`, because an
unmarked tool may change things. A person can override that per tool, and re-inspection keeps their choice.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from constellation.shared.config import child_env
from constellation.integrations.vendors.exceptions import NeedsLogin
from constellation.integrations.vendors.models import VendorTool

CONNECT_TIMEOUT_S = 30


@asynccontextmanager
async def open_session(server: dict[str, Any], headers: dict[str, str], auth: httpx2.Auth | None = None):
    """An initialized MCP ClientSession to one server config (stdio or http). Raises NeedsLogin on a 401."""
    if server.get("type", "stdio") == "stdio":
        async with _stdio_session(server) as session:
            yield session
    else:
        async with _http_session(server, headers, auth) as session:
            yield session


@asynccontextmanager
async def _stdio_session(server: dict[str, Any]):
    params = StdioServerParameters(command=server["command"], args=list(server.get("args") or []),
                                   env=child_env(server.get("env") or {}), cwd=server.get("cwd"))
    with open(os.devnull, "w") as quiet:  # the server's own log lines are not ours to show
        async with stdio_client(params, errlog=quiet) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


@asynccontextmanager
async def _http_session(server: dict[str, Any], headers: dict[str, str], auth: httpx2.Auth | None):
    all_headers = {**(server.get("headers") or {}), **headers}
    statuses: list[int] = []

    async def note_status(response: httpx2.Response) -> None:
        statuses.append(response.status_code)

    try:
        async with httpx2.AsyncClient(headers=all_headers, auth=auth, timeout=CONNECT_TIMEOUT_S,
                                      follow_redirects=True, event_hooks={"response": [note_status]}) as http:
            async with streamable_http_client(server["url"], http_client=http) as (read, write, *_):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
    except BaseException:
        # The MCP client reports any HTTP error as a generic MCPError, so the status is taken from the hook.
        if 401 in statuses:
            raise NeedsLogin(server["url"]) from None
        raise


async def list_tools(server_name: str, server: dict[str, Any], headers: dict[str, str],
                     auth: httpx2.Auth | None = None) -> list[VendorTool]:
    try:
        async with open_session(server, headers, auth) as session:
            listed = await session.list_tools()
    except BaseExceptionGroup as group:  # task groups wrap the one real error
        if len(group.exceptions) == 1:
            raise group.exceptions[0] from None
        raise
    return [VendorTool(server=server_name, name=t.name, description=(t.description or "")[:500],
                       access="read" if t.annotations and t.annotations.read_only_hint else "write")
            for t in listed.tools]


def merge_inspection(old: list[VendorTool], new: list[VendorTool]) -> tuple[list[VendorTool], list[str]]:
    """The new tool list with people's overrides kept, and the changes since `old` (empty on first inspection)."""
    before = {t.key: t for t in old}
    merged: list[VendorTool] = []
    drift: list[str] = []
    for tool in new:
        previous = before.get(tool.key)
        if previous is not None and previous.access_overridden:
            tool = tool.model_copy(update={"access": previous.access, "access_overridden": True})
        elif previous is not None and previous.access != tool.access:
            drift.append(f"now {tool.access}: {tool.name}")
        elif previous is None and old:
            drift.append(f"added: {tool.name}")
        merged.append(tool)
    new_keys = {t.key for t in new}
    drift += [f"removed: {t.name}" for t in old if t.key not in new_keys]
    return merged, drift
