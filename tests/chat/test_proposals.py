"""Deciding a proposal: once only, applied by the server, the outcome stored."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from constellation.workflows.chat.decisions import decide
from constellation.workflows.chat.exceptions import ProposalClosed
from constellation.graph.model.models import Node
from constellation.integrations.vendors.models import Vendor, VendorTool

USER = "user:test"


def proposal(env, kind="graph_change", payload=None):
    payload = payload or {"kind": "node",
                          "spec": {"id": "party:a", "type": "party", "name": "a", "props": {"kind": "team"}}}
    return env["services"].proposals.create(chat_id=None, kind=kind, payload=payload, reason="r")


def run(env, pid, action, value=None):
    return asyncio.run(decide(env["services"], pid, action, value, by="alice"))


def test_accept_graph_change_writes_locked_user_fact(chat_env):
    p = run(chat_env, proposal(chat_env).id, "accept")
    assert p.status == "applied" and p.decided_by == "alice"
    node = chat_env["graph"].get_node("party:a")
    assert node.locked and node.source == "user:alice"


def test_edit_replaces_the_spec(chat_env):
    run(chat_env, proposal(chat_env).id, "edit",
        {"id": "party:b", "type": "party", "name": "b", "props": {"kind": "team"}})
    assert chat_env["graph"].get_node("party:b") is not None and chat_env["graph"].get_node("party:a") is None


def test_accept_twice_409(chat_env):
    pid = proposal(chat_env).id
    run(chat_env, pid, "accept")
    with pytest.raises(ProposalClosed):
        run(chat_env, pid, "accept")
    with pytest.raises(ProposalClosed):
        run(chat_env, pid, "reject")


def test_concurrent_accept_reject_applies_once(chat_env):
    pid = proposal(chat_env).id

    def attempt(action):
        try:
            return run(chat_env, pid, action).status
        except ProposalClosed:
            return "closed"

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, ["accept", "reject", "accept", "reject"]))
    assert results.count("closed") == 3
    assert chat_env["services"].proposals.get(pid).status in ("applied", "rejected")
    with __import__("psycopg").connect(chat_env["db_url"]) as c:
        writes = c.execute("SELECT count(*) FROM graph_events WHERE target_id = 'party:a'").fetchone()[0]
    assert writes <= 1


def test_answer_proposal_answers_the_question(chat_env):
    g = chat_env["graph"]
    g.upsert_node(Node(id="application:pay", type="application", name="pay", confidence=1, source=USER), actor=USER)
    q = chat_env["services"].questions.add_question(scope="chat-1", subject_id="application:pay",
                                                    group="application:pay/questions", text="Who owns pay?")
    p = proposal(chat_env, "answer", {"question_id": q.id, "action": "edit", "value": "the payments team"})
    assert run(chat_env, p.id, "accept").status == "applied"
    assert chat_env["services"].questions.get(q.id).status.value == "answered"


def test_vendor_write_accept_calls_tool_once(chat_env, monkeypatch):
    from constellation.workflows.chat import decisions
    from constellation.integrations.vendors.models import ToolOutcome

    chat_env["services"].vendors.add(Vendor(
        id="slack", name="Slack", kind="mcp", source="https://x", status="ready",
        servers={"slack": {"type": "http", "url": "https://x"}},
        tools=[VendorTool(server="slack", name="send_message", access="write")]))
    calls = []

    async def fake_call_tool(vendor_id, server, tool, args, database_url=None):
        calls.append((vendor_id, server, tool, args))
        return ToolOutcome(ok=True, content="sent")

    monkeypatch.setattr(decisions.client, "call_tool", fake_call_tool)
    p = proposal(chat_env, "vendor_write", {"vendor_id": "slack", "server": "slack", "tool": "send_message",
                                            "args": {"text": "hi"}})
    done = run(chat_env, p.id, "accept")
    assert done.status == "applied" and done.outcome == {"ok": True, "content": "sent", "error": None}
    with pytest.raises(ProposalClosed):
        run(chat_env, p.id, "accept")
    assert calls == [("slack", "slack", "send_message", {"text": "hi"})]


def test_failed_vendor_write_is_failed_with_reason(chat_env, monkeypatch):
    from constellation.workflows.chat import decisions
    from constellation.integrations.vendors.models import ToolOutcome

    async def failing(*a, **k):
        return ToolOutcome(ok=False, error="channel_not_found")

    monkeypatch.setattr(decisions.client, "call_tool", failing)
    p = proposal(chat_env, "vendor_write", {"vendor_id": "slack", "server": "slack", "tool": "send_message",
                                            "args": {}})
    done = run(chat_env, p.id, "accept")
    assert done.status == "failed" and done.outcome["error"] == "channel_not_found"
