import asyncio
from types import SimpleNamespace

import pytest

from constellation.agents.models import AgentDef
from constellation.graph.models import Node, NodeType
from constellation.harness.base import RunTask, ToolSpec
from constellation.harness.privacy import GraphGrantStore, InMemoryGrantStore, PrivacyGate
from constellation.harness.runtime import ToolRegistrySDKRuntime
from constellation.harness.stub import StubRuntime, StubStep
from constellation.harness.tools import MODEL_MAX_CONFIDENCE, HarnessTools
from constellation.connectors.tools import ConnectorTools
from constellation.scanners.base import Scanner, ScanResult
from constellation.scanners.registry import ScannerRegistry


class FakeGraph:
    def __init__(self):
        self.nodes, self.edges = {}, {}
        self.store = SimpleNamespace(list_code_facts=lambda repo_id: [])

    def get_node(self, i):
        return self.nodes.get(i)

    def upsert_node(self, n, *, actor):
        self.nodes[n.id] = n
        return n

    def upsert_edge(self, e, *, actor):
        self.edges[e.id] = e
        return e

    def list_nodes(self, **kw):
        return list(self.nodes.values())

    def list_edges(self, *, src=None, **kw):
        return [e for e in self.edges.values() if src is None or e.src == src]

    def upsert_code_facts(self, facts, *, actor):
        return len(facts)


class FakePlugin:
    def search(self, scope, query):
        return {"hits": [query, "token=abc123secretvalue"], "scope": dict(scope)}


class FakeRegistry:
    def instantiate(self, category, subtype, endpoint_ref):
        return FakePlugin()


class DummyScanner(Scanner):
    name = "dummy"

    def supports(self, ctx):
        return True

    def scan(self, ctx, changed_files=None):
        return ScanResult()


def _conn(g, cid, category, subtype):
    g.upsert_node(Node(id=cid, type=NodeType.CONNECTOR, name=cid, confidence=1, source="user:u",
                       props={"category": category, "subtype": subtype, "endpoint_ref": "X"}), actor="user:u")


@pytest.fixture
def env():
    g = FakeGraph()
    _conn(g, "connector:logs", "logs_search", "idx")
    _conn(g, "connector:chat", "communication", "slack")
    g.upsert_node(Node(id="application:a", type=NodeType.APPLICATION, name="a", confidence=1, source="user:u"),
                  actor="user:u")
    from constellation.graph.models import Edge, EdgeType
    for c in ("connector:logs", "connector:chat"):
        t = EdgeType.LOGS_IN if c.endswith("logs") else EdgeType.NOTIFIES_VIA
        g.upsert_edge(Edge(type=t, src="application:a", dst=c, props={"index": "a-*"}, confidence=1, source="user:u"),
                      actor="user:u")
    gate = PrivacyGate()
    ht = HarnessTools(g, model_id="m1", scanners=ScannerRegistry([DummyScanner()]),
                      connectors=ConnectorTools(g, FakeRegistry()), gate=gate)
    return g, gate, ht, ht.registry()


def test_graph_write_source_scrub_and_cap(env):
    g, _, _, reg = env
    out = reg.call("graph_upsert_node", {"id": "application:b", "type": "application",
                                         "name": "b", "props": {"note": "password=hunter2hunter2 x"},
                                         "confidence": 0.99})
    assert "error" not in out
    n = g.nodes["application:b"]
    assert n.source == "model:m1" and n.confidence == MODEL_MAX_CONFIDENCE
    assert "hunter2" not in n.props["note"]
    reg.call("graph_upsert_edge", {"type": "depends_on", "src": "application:a", "dst": "application:b"})
    assert g.edges["depends_on:application:a>application:b"].source == "model:m1"


def test_list_and_run_scanner_generic(env):
    _, _, _, reg = env
    assert reg.call("list_scanners")["result"][0]["name"] == "dummy"
    out = reg.call("run_scanner", {"name": "dummy", "root": "/tmp", "repo_id": "repository:r"})
    assert out["result"]["supported"] is True


def test_connector_call_scrubbed_and_scope_injected(env):
    _, _, _, reg = env
    out = reg.call("call_connector", {"app_id": "application:a", "connector_id": "connector:logs",
                                      "method": "search", "args": {"query": "q"}})["result"]
    assert out["scope"] == {"index": "a-*"} and "abc123secretvalue" not in str(out)


def test_private_source_denied_until_grant(env):
    _, gate, _, reg = env
    asked = []
    gate.ask = asked.append
    call = {"app_id": "application:a", "connector_id": "connector:chat", "method": "search", "args": {"query": "q"}}
    out = reg.call("call_connector", call)
    assert out.get("denied") and out["source"] == "slack"
    assert asked and asked[0].group == "privacy"
    assert reg.call("run_skill_script", {"category": "communication", "subtype": "slack", "script": "x.py"})["denied"]
    gate.store.grant("slack", by="u")
    assert "result" in reg.call("call_connector", call)


def test_scanner_named_as_private_source_denied(env):
    _, _, _, reg = env
    assert reg.call("run_scanner", {"name": "session_history", "root": "/tmp", "repo_id": "repository:r"})["denied"]


def test_graph_grant_store_is_user_fact():
    g = FakeGraph()
    s = GraphGrantStore(g)
    assert not s.is_granted("slack")
    s.grant("slack", by="pd")
    n = g.nodes["party:user"]
    assert s.is_granted("slack") and n.source == "user:pd" and n.locked and n.confidence == 1.0
    s.revoke("slack", by="pd")
    assert not s.is_granted("slack")
    m = InMemoryGrantStore()
    m.grant("chat", by="u")
    assert m.is_granted("chat") and not m.is_granted("slack")


def _agent(**kw):
    return AgentDef(id="agent:t", name="t", system_prompt="p", **kw)


def test_stub_runs_scripted_tools(env):
    _, _, _, reg = env
    rt = StubRuntime(reg, [StubStep(tool="list_scanners", cost_usd=0.1), StubStep(tool="nope")])
    res = asyncio.run(rt.run(_agent(tools=["list_scanners"]), RunTask(instruction="go")))
    assert res.ok and res.turns == 2 and res.cost_usd == pytest.approx(0.1)
    assert rt.calls[0]["result"][0]["name"] == "dummy" and "error" in rt.calls[1]
    assert rt.last_tools == ["list_scanners"]


def test_stub_turn_cap_reports_over_limit(env):
    _, _, _, reg = env
    rt = StubRuntime(reg, [StubStep(tool="list_scanners")] * 5)
    res = asyncio.run(rt.run(_agent(max_turns=2), RunTask(instruction="go")))
    assert not res.ok and res.turns > 2 and "capped" in res.error


def test_stub_budget_cap_reports_over_limit(env):
    _, _, _, reg = env
    rt = StubRuntime(reg, [StubStep(tool="list_scanners", cost_usd=0.4)] * 5)
    res = asyncio.run(rt.run(_agent(max_budget_usd=0.5), RunTask(instruction="go")))
    assert not res.ok and res.cost_usd > 0.5


def test_sdk_runtime_smoke_passes_caps(env):
    _, _, _, reg = env
    rt = ToolRegistrySDKRuntime(reg)
    opts = rt.build_options(_agent(max_turns=7, max_budget_usd=1.5, tools=["list_scanners"]), [], [])
    assert opts.max_turns == 7 and opts.max_budget_usd == 1.5
    assert opts.allowed_tools == ["mcp__constellation__list_scanners"]
