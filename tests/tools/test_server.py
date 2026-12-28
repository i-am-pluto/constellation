"""Constellation's own tools, served over MCP at /mcp to whichever harness runs the agent."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from constellation.graph.model.models import Node
from constellation.workflows.tools.models import RunContext
from constellation.workflows.tools.server import constellation_mcp_config

SCANNER = "scanner:test"


async def _session_call(url: str, token: str, fn):
    import httpx2  # the mcp client's HTTP library

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await fn(session)


def call(live, context: RunContext, fn):
    token = live["tokens"].issue(context)
    return asyncio.run(_session_call(live["url"], token, fn))


def tool_json(result) -> object:
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


CHAT = RunContext(run_id="r1", chat_id="chat-1")
ONBOARDING = RunContext(run_id="r2", job_id="job-1", may_write_model_facts=True)


def test_rejects_missing_or_unknown_token(live):
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    assert httpx.post(live["url"], json=body).status_code == 401
    assert httpx.post(live["url"], json=body, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_revoked_token_rejected(live):
    token = live["tokens"].issue(CHAT)
    live["tokens"].revoke(token)
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    assert httpx.post(live["url"], json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_lists_tools_with_read_only_hints(live, clean):
    async def names(session):
        return {t.name: t.annotations.read_only_hint for t in (await session.list_tools()).tools}

    chat_tools = call(live, CHAT, names)
    assert chat_tools["search_graph"] is True and chat_tools["get_application"] is True
    assert chat_tools["propose_graph_change"] is False
    assert "record_model_fact" not in chat_tools
    assert "record_model_fact" in call(live, ONBOARDING, names)


def test_search_graph_returns_scrubbed_briefs(live, clean):
    live["graph"].upsert_node(Node(id="application:payments", type="application", name="payments",
                                   props={"note": "token=supersecretvalue123"}, confidence=0.9, source=SCANNER),
                              actor=SCANNER)

    async def search(session):
        return tool_json(await session.call_tool("search_graph", {"query": "pay"}))

    hits = call(live, CHAT, search)
    assert hits == [{"id": "application:payments", "type": "application", "name": "payments", "confidence": 0.9,
                     "locked": False, "source": SCANNER}]


def test_record_model_fact_refused_without_permission(live, clean):
    async def write(session):
        return await session.call_tool("record_model_fact", {"kind": "node", "how": "infer", "spec": {
            "id": "application:x", "type": "application", "name": "x"}})

    result = call(live, CHAT, write)
    assert result.is_error and "not available" in result.content[0].text
    assert live["graph"].get_node("application:x") is None


def test_record_model_fact_caps_confidence_and_records_how(live, clean):
    async def write(session):
        return tool_json(await session.call_tool("record_model_fact", {
            "kind": "node", "how": "read/README.md", "confidence": 0.99,
            "spec": {"id": "application:x", "type": "application", "name": "x"}}))

    call(live, ONBOARDING, write)
    node = live["graph"].get_node("application:x")
    assert node.confidence == 0.85 and node.source == "model:claude:read/README.md"


def test_propose_graph_change_creates_proposal_and_returns_immediately(live, clean):
    live["graph"].upsert_node(Node(id="application:pay", type="application", name="pay", confidence=0.9,
                                   source=SCANNER), actor=SCANNER)

    async def propose(session):
        return tool_json(await session.call_tool("propose_graph_change", {
            "kind": "node", "reason": "the README names the team",
            "spec": {"id": "party:team-pay", "type": "party", "name": "team pay", "props": {"kind": "team"}}}))

    out = call(live, CHAT, propose)
    assert out["status"] == "pending" and out["proposal_id"]
    stored = live["services"].proposals.get(out["proposal_id"])
    assert stored.chat_id == "chat-1" and stored.kind == "graph_change" and stored.status == "pending"
    assert live["graph"].get_node("party:team-pay") is None  # nothing written until a person accepts


def test_propose_graph_change_rejects_invalid_spec(live, clean):
    async def propose(session):
        return await session.call_tool("propose_graph_change", {"kind": "edge", "reason": "r",
                                                                "spec": {"type": "owned_by", "src": "application:no",
                                                                         "dst": "party:no"}})

    result = call(live, CHAT, propose)
    assert result.is_error and "not in the graph" in result.content[0].text


def test_mcp_config_shape():
    assert constellation_mcp_config("http://127.0.0.1:7811", "tok") == {
        "type": "http", "url": "http://127.0.0.1:7811/mcp", "headers": {"Authorization": "Bearer tok"}}


def test_app_serves_mcp_behind_run_token(db_url, monkeypatch):
    from fastapi.testclient import TestClient

    from constellation.api.app import create_app

    monkeypatch.setenv("DATABASE_URL", db_url)
    app = create_app()
    with TestClient(app) as client:
        body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        assert client.post("/mcp", json=body).status_code == 401
        token = app.state.run_tokens.issue(CHAT)
        ok = client.post("/mcp", json=body, headers={"Authorization": f"Bearer {token}",
                                                     "Accept": "application/json, text/event-stream"})
        assert ok.status_code == 200, ok.text
