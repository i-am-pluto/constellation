from __future__ import annotations

import pytest

from constellation.connectors.registry import discover
from constellation.connectors.scrub import scrub
from constellation.connectors.skillchain import SkillChainError, resolve
from constellation.connectors.tools import ConnectorTools, ToolError
from constellation.graph.models import Edge, EdgeType, Node, NodeType


def _node(id_, type_, **props):
    return Node(id=id_, type=type_, name=id_.split(":")[1], props=props, confidence=0.9, source="scanner:t")


APP = _node("application:a", NodeType.APPLICATION)
CONN = _node("connector:d", NodeType.CONNECTOR, category="logs_search", subtype="dummy", endpoint_ref="DUMMY_URL")


def _edge(**props):
    return Edge(type=EdgeType.LOGS_IN, src=APP.id, dst=CONN.id, props=props, confidence=0.9, source="scanner:t")


class FakeGraph:
    def __init__(self, edge):
        self.nodes = {n.id: n for n in (APP, CONN)}
        self.edges = [edge]

    def get_node(self, i):
        return self.nodes.get(i)

    def list_edges(self, **kw):
        return [e for e in self.edges if kw.get("src") in (None, e.src)]


def test_dummy_listed_without_core_edit(plugins_dir):
    reg = discover(plugins_dir, use_entry_points=False)
    assert not reg.errors, reg.errors
    assert ("logs_search", "dummy") in [(p.category, p.subtype) for p in reg.plugins()]
    # unknown category directory works with no code change
    assert "brand_new_cat" in [c.name for c in reg.categories()]
    assert reg.plugin("brand_new_cat", "thing").skill_path is not None
    assert len(reg.categories()) >= 8


def test_real_plugin_dirs_discoverable():
    reg = discover(use_entry_points=False)
    assert {c.name for c in reg.categories()} >= {
        "communication", "task_tracking", "logs_search", "cost_observability",
        "kubernetes_observability", "alerting", "source_control", "knowledge_docs"}


def test_validation_rejects_wrong_interface(plugins_dir):
    bad = plugins_dir / "alerting" / "bad"
    bad.mkdir(parents=True)
    (bad / "plugin.py").write_text(
        "from constellation.connectors.base import SubtypePlugin\n"
        "class B(SubtypePlugin):\n    category='alerting'\n    subtype='bad'\n")
    reg = discover(plugins_dir, use_entry_points=False)
    assert any("alerting/bad" in e and "does not implement" in e for e in reg.errors)
    assert ("alerting", "bad") not in [(p.category, p.subtype) for p in reg.plugins()]


def test_chain_order_and_edge_params(plugins_dir):
    reg = discover(plugins_dir, use_entry_points=False)
    chain = resolve(APP, CONN, _edge(skill="my-app-skill", index="idx-*"), reg)
    kinds = [k for k, _ in chain.ordered()]
    assert kinds == ["app", "category", "subtype", "edge_params"]
    assert chain.app_skill == "my-app-skill"
    assert chain.edge_params == {"index": "idx-*"}
    assert chain.subtype_skill.endswith("dummy/SKILL.md")


def test_app_skill_from_node_and_optional(plugins_dir):
    reg = discover(plugins_dir, use_entry_points=False)
    app = _node("application:a", NodeType.APPLICATION, skill="node-skill")
    assert resolve(app, CONN, _edge(), reg).app_skill == "node-skill"
    chain = resolve(APP, CONN, _edge(), reg)
    assert chain.app_skill is None
    assert [k for k, _ in chain.ordered()] == ["category", "subtype", "edge_params"]


def test_missing_subtype_skill(plugins_dir):
    (plugins_dir / "logs_search" / "dummy" / "SKILL.md").unlink()
    reg = discover(plugins_dir, use_entry_points=False)
    with pytest.raises(SkillChainError, match="subtype skill"):
        resolve(APP, CONN, _edge(), reg)


def test_missing_category_skill(plugins_dir, tmp_path):
    cats = tmp_path / "cats"
    (cats / "logs_search").mkdir(parents=True)
    reg = discover(plugins_dir, cats, use_entry_points=False)
    with pytest.raises(SkillChainError, match="category skill"):
        resolve(APP, CONN, _edge(), reg)


def test_unknown_plugin(plugins_dir):
    reg = discover(plugins_dir, use_entry_points=False)
    other = _node("connector:x", NodeType.CONNECTOR, category="logs_search", subtype="nope")
    with pytest.raises(SkillChainError):
        resolve(APP, other, _edge(), reg)


def test_tools_list_and_call(plugins_dir):
    reg = discover(plugins_dir, use_entry_points=False)
    tools = ConnectorTools(FakeGraph(_edge(index="idx-*")), reg)
    refs = tools.list_connectors(APP.id)
    assert [r.node_id for r in refs] == [CONN.id] and refs[0].scope == {"index": "idx-*"}
    assert tools.resolve_skill_chain(APP.id, CONN.id).category_skill
    assert tools.call_method(APP.id, CONN.id, "search", query="err") == [{"q": "err", "index": "idx-*", "ref": "DUMMY_URL"}]
    assert tools.call_method(APP.id, CONN.id, "raw_query", body={"a": 1}) == {"echo": {"a": 1}}
    with pytest.raises(ToolError):
        tools.call_method(APP.id, CONN.id, "_private")
    with pytest.raises(ToolError):
        tools.call_method(APP.id, CONN.id, "missing")


def test_run_script_ok_and_scrubbed(plugins_dir):
    tools = ConnectorTools(FakeGraph(_edge()), discover(plugins_dir, use_entry_points=False))
    out = tools.run_script("logs_search", "dummy", "hello.py", ["x"], scope={"k": "v"})
    assert out["returncode"] == 0 and "hi ['x']" in out["stdout"] and '"k": "v"' in out["stdout"]
    assert "bob@example.org" not in out["stdout"]


@pytest.mark.parametrize("bad", ["../../../secret.py", "/etc/passwd", "../plugin.py", ""])
def test_run_script_path_escape_rejected(plugins_dir, bad):
    tools = ConnectorTools(FakeGraph(_edge()), discover(plugins_dir, use_entry_points=False))
    with pytest.raises(ToolError):
        tools.run_script("logs_search", "dummy", bad)


def test_run_script_symlink_escape_rejected(plugins_dir, tmp_path):
    (plugins_dir / "logs_search" / "dummy" / "scripts" / "link.py").symlink_to(tmp_path / "secret.py")
    tools = ConnectorTools(FakeGraph(_edge()), discover(plugins_dir, use_entry_points=False))
    with pytest.raises(ToolError):
        tools.run_script("logs_search", "dummy", "link.py")


def test_scrub(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_ORG_EMAIL_DOMAINS", "acme.example")
    s = scrub("token=abc123def456 Bearer abcdefghijkl1234 mail a@acme.example b@gmail.com "
              "acct 1234567890123 AKIAABCDEFGHIJKLMNOP port 8080 url https://u:pw@host/x")
    assert "abc123def456" not in s and "abcdefghijkl1234" not in s
    assert "a@acme.example" in s and "b@gmail.com" not in s
    assert "1234567890123" not in s and "AKIA" not in s and "u:pw" not in s
    assert "8080" in s
