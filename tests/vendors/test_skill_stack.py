"""The four layers on an edge (node, category, subtype, connector) and how a run is assembled."""

from __future__ import annotations

import asyncio

import psycopg
import pytest

from constellation.integrations.connectors.assembly import connections_for, skill_stack
from constellation.workflows.tools.assembly import run_assembly
from constellation.graph.model.models import Edge, Node
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.workflows.tools.models import RunContext
from constellation.integrations.vendors import tokens
from constellation.integrations.vendors.exceptions import LoginExpired
from constellation.integrations.vendors.models import SkillInfo, StoredLogin, Vendor, VendorTool
from constellation.integrations.vendors.store import VendorStore

APP = "application:pay"
USER = "user:test"


@pytest.fixture
def graph(clean_vendors):
    with psycopg.connect(clean_vendors, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes, vendor_tokens RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(clean_vendors))


def vendor(vid="notion", status="ready", servers=None):
    return Vendor(id=vid, name=vid.title(), kind="plugin", source="/x", plugin_dir=f"/data/vendors/{vid}",
                  status=status, categories=["docs"],
                  servers=servers or {vid: {"type": "http", "url": f"https://mcp.{vid}.example/mcp"}},
                  skills=[SkillInfo(name=f"{vid}-search", description="Find pages", path="/x/SKILL.md")],
                  tools=[VendorTool(server=vid, name="search", access="read"),
                         VendorTool(server=vid, name="create-page", access="write")])


def seed(graph, vendor_id="notion", info="Space ENG, page 1234 is the runbook index."):
    for node in (Node(id=APP, type="application", name="pay", confidence=1, source=USER),
                 Node(id=f"connector:{vendor_id}-eng", type="connector", name=f"{vendor_id} eng", confidence=1,
                      source=USER, props={"vendor_id": vendor_id, "account": "eng workspace"})):
        graph.upsert_node(node, actor=USER)
    graph.upsert_edge(Edge(type="documented_in", src=APP, dst=f"connector:{vendor_id}-eng", confidence=1,
                           source=USER, connection_info=info), actor=USER)


def test_connections_for_application(graph):
    seed(graph)
    [ref] = connections_for(graph, APP)
    assert (ref.edge_type, ref.category, ref.vendor_id, ref.account) == ("documented_in", "docs", "notion",
                                                                         "eng workspace")
    assert ref.connection_info.startswith("Space ENG")


def test_stack_order_node_category_subtype_connector(graph):
    seed(graph)
    [ref] = connections_for(graph, APP)
    text = skill_stack(ref, vendor().model_copy(update={"subtype": "notion"}))
    positions = [text.index(part) for part in ("# Application", "# Docs", "# Notion", "notion:notion-search",
                                               "## 4. Connector: notion eng", "Space ENG")]
    assert positions == sorted(positions)
    assert "create-page" in text and "propose_vendor_action" in text  # write tools are named as proposals only
    assert "Warning" not in text


def test_a_vendor_for_another_category_is_named_not_blocked(graph):
    seed(graph)
    [ref] = connections_for(graph, APP)
    text = skill_stack(ref, vendor().model_copy(update={"categories": ["logs"]}))
    assert "Warning: Notion is set up for logs, not docs" in text
    assert "notion/search" in text and "Space ENG" in text


def test_the_run_prompt_of_an_application_carries_its_node_skill(graph, clean_vendors):
    seed(graph)
    assembly = asyncio.run(run_assembly(graph, VendorStore(clean_vendors),
                                        RunContext(run_id="r", chat_id="c", application_id=APP)))
    assert "# Application" in assembly.prompt_skill_index


def test_stack_without_connection_info_says_so(graph):
    seed(graph, info="")
    [ref] = connections_for(graph, APP)
    assert "No connection info yet" in skill_stack(ref, vendor())


def test_write_tools_never_in_allowed_tools(graph, clean_vendors):
    seed(graph)
    store = VendorStore(clean_vendors)
    store.add(vendor())
    assembly = asyncio.run(run_assembly(graph, store, RunContext(run_id="r", chat_id="c", application_id=APP)))
    assert ("notion", "search") in assembly.allowed_tools
    assert ("notion", "create-page") not in assembly.allowed_tools
    assert ("notion", "create-page") in assembly.blocked_tools
    assert ("constellation", "search_graph") in assembly.allowed_tools
    assert [str(p) for p in assembly.skill_dirs] == ["/data/vendors/notion"]


def test_disabled_or_needs_login_vendor_excluded_with_note(graph, clean_vendors):
    seed(graph)
    seed(graph, "slack")
    store = VendorStore(clean_vendors)
    store.add(vendor())
    store.add(vendor("slack", status="needs_login"))
    assembly = asyncio.run(run_assembly(graph, store, RunContext(run_id="r", chat_id="c", application_id=APP)))
    assert set(assembly.mcp_servers) == {"notion"}
    assert "slack" in assembly.prompt_skill_index and "log in" in assembly.prompt_skill_index
    assert "documented_in" in assembly.prompt_skill_index and "load_connection" in assembly.prompt_skill_index


def test_headers_injected_not_in_prompt(graph, clean_vendors, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "k")
    seed(graph)
    store = VendorStore(clean_vendors)
    store.add(vendor())
    tokens.save("notion", "notion", StoredLogin(kind="static", secret={"token": "tok-secret-123"}),
                clean_vendors)
    assembly = asyncio.run(run_assembly(graph, store, RunContext(run_id="r", chat_id="c", application_id=APP)))
    assert assembly.mcp_servers["notion"]["headers"] == {"Authorization": "Bearer tok-secret-123"}
    assert "tok-secret-123" not in assembly.prompt_skill_index


def test_no_application_means_all_ready_vendors(graph, clean_vendors):
    store = VendorStore(clean_vendors)
    store.add(vendor())
    store.add(vendor("jira", status="disabled"))
    assembly = asyncio.run(run_assembly(graph, store, RunContext(run_id="r", chat_id="c")))
    assert set(assembly.mcp_servers) == {"notion"}


def test_private_vendor_needs_grant(graph, clean_vendors):
    seed(graph, "slack")
    store = VendorStore(clean_vendors)
    store.add(vendor("slack").model_copy(update={"categories": ["comms"]}))
    ctx = RunContext(run_id="r", chat_id="c", application_id=APP)
    denied = asyncio.run(run_assembly(graph, store, ctx))
    assert denied.mcp_servers == {} and denied.needs_grant == ["slack"] and "grant:slack" in denied.prompt_skill_index
    allowed = asyncio.run(run_assembly(graph, store, ctx, granted=lambda v: v == "slack"))
    assert set(allowed.mcp_servers) == {"slack"} and allowed.needs_grant == []


@pytest.mark.parametrize("failure", ["expired", "key_changed", "key_missing", "bad_refresh"])
def test_unusable_login_skips_vendor_and_marks_needs_login(graph, clean_vendors, monkeypatch, failure):
    import pydantic

    from constellation.integrations.vendors import client
    from constellation.integrations.vendors.exceptions import SecretKeyMissing

    class Refresh(pydantic.BaseModel):
        access_token: str

    def bad_refresh():
        try:
            Refresh.model_validate({})
        except pydantic.ValidationError as exc:
            return exc

    error = {"expired": LoginExpired(), "key_changed": ValueError("cannot decrypt"),
             "key_missing": SecretKeyMissing(), "bad_refresh": bad_refresh()}[failure]

    async def fail(*_args, **_kw):
        raise error

    monkeypatch.setattr(client, "server_config", fail)
    seed(graph)
    store = VendorStore(clean_vendors)
    store.add(vendor())
    assembly = asyncio.run(run_assembly(graph, store, RunContext(run_id="r", chat_id="c", application_id=APP)))
    assert assembly.mcp_servers == {} and "notion" in assembly.prompt_skill_index
    assert store.get("notion").status == "needs_login"
