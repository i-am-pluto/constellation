"""Chat tools for an application's connections: list them, load one edge's skill stack, propose vendor writes."""

from __future__ import annotations

import pytest

from constellation.graph.model.models import Edge, Node
from constellation.workflows.tools.models import RunContext, ToolCall
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.connection_tools import list_connections, load_connection, propose_vendor_action
from constellation.integrations.vendors.models import Vendor, VendorTool
from constellation.integrations.vendors.store import VendorStore

USER = "user:test"
CHAT = RunContext(run_id="r", chat_id="chat-9")


@pytest.fixture
def setup(live, clean):
    import psycopg

    with psycopg.connect(live["services"].proposals.database_url, autocommit=True) as c:
        c.execute("TRUNCATE vendors CASCADE")
    store = VendorStore(live["services"].proposals.database_url)
    live["services"].vendors = store
    store.add(Vendor(id="slack", name="Slack", kind="mcp", source="https://x", status="ready",
                     servers={"slack": {"type": "http", "url": "https://x"}},
                     tools=[VendorTool(server="slack", name="read_channel", access="read"),
                            VendorTool(server="slack", name="send_message", access="write")]))
    g = live["graph"]
    g.upsert_node(Node(id="application:pay", type="application", name="pay", confidence=1, source=USER), actor=USER)
    g.upsert_node(Node(id="connector:slack-eng", type="connector", name="slack eng", confidence=1, source=USER,
                       props={"vendor_id": "slack"}), actor=USER)
    g.upsert_edge(Edge(type="notifies_via", src="application:pay", dst="connector:slack-eng", confidence=1,
                       source=USER, connection_info="Post incidents to #pay-oncall."), actor=USER)
    yield live
    live["services"].vendors = None


def call(live, fn, args):
    return fn(ToolCall(live["services"], CHAT, args))


def test_list_and_load(setup):
    [conn] = call(setup, list_connections, {"app_id": "application:pay"})
    assert conn["category"] == "comms" and conn["vendor"] == "Slack" and conn["vendor_status"] == "ready"
    text = call(setup, load_connection, {"edge_id": conn["edge_id"]})
    assert "# Comms" in text and "#pay-oncall" in text
    with pytest.raises(ToolFailure):
        call(setup, load_connection, {"edge_id": "nope"})


def test_propose_vendor_action_only_for_write_tools(setup):
    out = call(setup, propose_vendor_action, {"vendor_id": "slack", "server": "slack", "tool": "send_message",
                                              "args": {"channel": "#pay-oncall", "text": "hi"}, "reason": "asked"})
    proposal = setup["services"].proposals.get(out["proposal_id"])
    assert proposal.kind == "vendor_write" and proposal.payload["tool"] == "send_message"
    with pytest.raises(ToolFailure, match="read tool"):
        call(setup, propose_vendor_action, {"vendor_id": "slack", "server": "slack", "tool": "read_channel",
                                            "args": {}, "reason": "x"})
    with pytest.raises(ToolFailure, match="no tool"):
        call(setup, propose_vendor_action, {"vendor_id": "slack", "server": "slack", "tool": "nope", "args": {},
                                            "reason": "x"})


def test_vendor_write_sends_what_the_model_wrote(setup):
    """The card shows, and an accepted write sends, the exact arguments: redacting an email or a commit hash
    would post "[REDACTED:email]" to the vendor."""
    args = {"channel": "#pay-oncall", "text": "alice@example.com: deploy 9f20fa7c21fbfe1234567890abcdef1234567890"}
    out = call(setup, propose_vendor_action, {"vendor_id": "slack", "server": "slack", "tool": "send_message",
                                              "args": args, "reason": "asked"})
    assert setup["services"].proposals.get(out["proposal_id"]).payload["args"] == args
