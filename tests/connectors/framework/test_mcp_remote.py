from __future__ import annotations

import json
import logging
import time

import pytest

from constellation.connectors.mcp_remote import McpRemote, Unavailable
from tests.connectors.framework.fake_mcp_server import FakeMcp

OLD, NEW = "FAKE-TOKEN-OLD-0001", "FAKE-TOKEN-NEW-0002"


def creds(tmp_path, url="", new_exp=None, entries=None):
    new_exp = new_exp if new_exp is not None else int((time.time() + 3600) * 1000)
    data = {"mcpOAuth": entries or {
        "plugin:acme:svc|aaa": {"accessToken": OLD, "expiresAt": new_exp - 1000, "serverUrl": url},
        "plugin:acme:svc|bbb": {"accessToken": NEW, "expiresAt": new_exp, "serverUrl": url},
        "plugin:other:x|ccc": {"accessToken": "FAKE-OTHER", "expiresAt": new_exp + 5000, "serverUrl": url},
    }}
    p = tmp_path / "creds.json"
    p.write_text(json.dumps(data))
    return p


def client(srv, p, tools=("ping",)):
    return McpRemote("plugin:acme:svc", credentials_path=p, allowed_tools=frozenset(tools), url=srv.url)


def test_newest_entry_and_json(tmp_path):
    with FakeMcp() as srv:
        out = client(srv, creds(tmp_path)).call("ping", {"a": 1})
    assert out[0]["text"].startswith("pong:")
    assert {r["auth"] for r in srv.requests} == {f"Bearer {NEW}"}
    assert [r["method"] for r in srv.requests] == ["initialize", "notifications/initialized", "tools/call"]


def test_sse_and_session_echo(tmp_path):
    with FakeMcp(sse=True, session_id="sess-1") as srv:
        out = client(srv, creds(tmp_path)).call("ping", {})
    assert out[0]["type"] == "text"
    assert [r["session"] for r in srv.requests] == [None, "sess-1", "sess-1"]


def test_429_then_success(tmp_path):
    with FakeMcp(fail_429=2) as srv:
        assert client(srv, creds(tmp_path)).call("ping", {})
    assert [r["method"] for r in srv.requests].count("tools/call") == 3


def test_429_gives_up(tmp_path):
    with FakeMcp(fail_429=10) as srv:
        with pytest.raises(Unavailable):
            client(srv, creds(tmp_path)).call("ping", {})
    assert [r["method"] for r in srv.requests].count("tools/call") == 4


def test_expired_token_no_leak(tmp_path):
    p = creds(tmp_path, new_exp=int((time.time() - 10) * 1000))
    c = McpRemote("plugin:acme:svc", url="http://127.0.0.1:1/x", credentials_path=p, allowed_tools={"ping"})
    with pytest.raises(Unavailable) as ei:
        c.call("ping", {})
    for s in (str(ei.value), repr(ei.value), repr(c)):
        assert NEW not in s and OLD not in s
    assert "re-authenticate" in str(ei.value)


def test_rejected_token(tmp_path):
    with FakeMcp(status=401) as srv:
        with pytest.raises(Unavailable) as ei:
            client(srv, creds(tmp_path)).call("ping", {})
    assert "re-authenticate" in str(ei.value) and NEW not in str(ei.value)


def test_missing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_MCP_CREDENTIALS", str(tmp_path / "nope.json"))
    with pytest.raises(Unavailable, match="no stored login"):
        McpRemote("plugin:acme:svc", allowed_tools={"ping"}).call("ping", {})


def test_no_matching_entry(tmp_path):
    with pytest.raises(Unavailable, match="no stored login"):
        McpRemote("plugin:zzz", credentials_path=creds(tmp_path), allowed_tools={"ping"}).call("ping", {})


def test_allowlist_refused_before_network(tmp_path):
    # unreachable url and missing creds: PermissionError must come first
    c = McpRemote("plugin:acme:svc", url="http://127.0.0.1:1/x", credentials_path=tmp_path / "none", allowed_tools={"ping"})
    with pytest.raises(PermissionError):
        c.call("delete_everything", {})


def test_env_credentials_path(tmp_path, monkeypatch):
    with FakeMcp() as srv:
        monkeypatch.setenv("CONSTELLATION_MCP_CREDENTIALS", str(creds(tmp_path)))
        assert McpRemote("plugin:acme:svc", url=srv.url, allowed_tools={"ping"}).call("ping", {})


def test_token_not_in_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    with FakeMcp() as srv:
        client(srv, creds(tmp_path)).call("ping", {})
        with pytest.raises(Unavailable):
            McpRemote("plugin:acme:svc", url=srv.url, credentials_path=creds(tmp_path, new_exp=1), allowed_tools={"ping"}).call("ping", {})
    assert NEW not in caplog.text and OLD not in caplog.text
