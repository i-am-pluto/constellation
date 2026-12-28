"""Asking a vendor's MCP servers for their tools, and keeping a person's decisions across re-inspection."""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from constellation.integrations.vendors.exceptions import NeedsLogin
from constellation.integrations.vendors.inspect import list_tools, merge_inspection
from constellation.integrations.vendors.models import VendorTool
from tests.vendors.conftest import echo_stdio


def test_list_tools_classifies_by_read_only_hint():
    tools = asyncio.run(list_tools("echo", echo_stdio(), {}))
    assert {(t.name, t.access) for t in tools} == {("echo", "read"), ("shout", "write")}
    assert all(t.server == "echo" and not t.access_overridden for t in tools)


def tool(name, access="read", overridden=False):
    return VendorTool(server="s", name=name, description="", access=access, access_overridden=overridden)


def test_override_survives_reinspect_and_drift_is_reported():
    old = [tool("search"), tool("post", "write"), tool("gone"), tool("delete", "read", overridden=True)]
    new = [tool("search", "write"), tool("post", "write"), tool("delete", "write"), tool("fresh")]
    merged, drift = merge_inspection(old, new)
    by_name = {t.name: t for t in merged}
    assert by_name["delete"].access == "read" and by_name["delete"].access_overridden  # the person's call stands
    assert by_name["search"].access == "write"
    assert set(drift) == {"added: fresh", "removed: gone", "now write: search"}


def test_first_inspection_has_no_drift():
    assert merge_inspection([], [tool("a")])[1] == []


@pytest.fixture
def needs_login_server():
    async def mcp(_request):
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers={
            "WWW-Authenticate": 'Bearer resource_metadata="http://127.0.0.1/.well-known/oauth-protected-resource"'})

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(Starlette(routes=[Route("/mcp", mcp, methods=["GET", "POST", "DELETE"])]),
                                           host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True


def test_http_401_means_needs_login(needs_login_server):
    with pytest.raises(NeedsLogin):
        asyncio.run(list_tools("remote", {"type": "http", "url": needs_login_server}, {}))


def test_stdio_vendor_does_not_inherit_server_secrets(monkeypatch):
    """Vendor code (possibly fetched from git) must not get the encryption key or the database URL."""
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "fernet-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@h/db")
    seen = {}

    def fake_stdio_client(params, errlog=None):
        seen["env"] = params.env
        raise RuntimeError("stop here")

    monkeypatch.setattr("constellation.integrations.vendors.inspect.stdio_client", fake_stdio_client)
    with pytest.raises(RuntimeError):
        asyncio.run(list_tools("echo", {**echo_stdio(), "env": {"TOKEN": "t"}}, {}))
    assert "CONSTELLATION_SECRET_KEY" not in seen["env"] and "DATABASE_URL" not in seen["env"]
    assert seen["env"]["TOKEN"] == "t" and "PATH" in seen["env"]
