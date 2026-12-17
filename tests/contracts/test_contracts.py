import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import constellation
from constellation.connectors.base import Category, SkillChain
from constellation.graph.models import (
    EDGE_TYPE_REGISTRY, CodeFact, Edge, EdgeType, Node, NodeType, edge_id, source_rank,
)

CATEGORIES = [
    "communication", "task_tracking", "logs_search", "cost_observability",
    "kubernetes_observability", "alerting", "source_control", "knowledge_docs",
]
ROOT = Path(constellation.__file__).parent


@pytest.mark.parametrize("cat", CATEGORIES)
def test_category_skeleton(cat):
    d = ROOT / "connectors" / "categories" / cat
    assert (d / "interface.py").is_file()
    assert (d / "SKILL.md").is_file()
    assert (ROOT / "connectors" / "plugins" / cat).is_dir()
    mod = importlib.import_module(f"constellation.connectors.categories.{cat}.interface")
    classes = [v for v in vars(mod).values()
               if isinstance(v, type) and issubclass(v, Category) and v is not Category]
    assert len(classes) == 1 and classes[0].category == cat


def test_alerting_interface():
    from constellation.connectors.categories.alerting.interface import Alerting

    for m in ("poll", "oncall", "routing"):
        assert m in Alerting.__abstractmethods__
    assert "receive" not in Alerting.__abstractmethods__


def test_edge_registry_complete():
    assert len(EdgeType) == 15
    assert set(EDGE_TYPE_REGISTRY) == set(EdgeType)
    assert all(s.allowed for s in EDGE_TYPE_REGISTRY.values())
    assert EDGE_TYPE_REGISTRY[EdgeType.ROUTES_TO].allows(NodeType.CONNECTOR, NodeType.CONNECTOR)


def test_node_types():
    assert {t.value for t in NodeType} == {
        "application", "repository", "deployment", "connector", "party", "task", "document"}


def test_source_rank_and_validation():
    assert source_rank("user:u1") > source_rank("scanner:k8s+tool:x") > source_rank("model:claude-x")
    with pytest.raises(ValueError):
        Node(id="application:a", type=NodeType.APPLICATION, name="a", confidence=0.9, source="bogus")


def test_node_edge_shape():
    n = Node(id="application:pay", type=NodeType.APPLICATION, name="pay", confidence=0.9, source="scanner:k8s")
    assert not n.locked and not n.tombstoned
    with pytest.raises(ValueError):
        Node(id="repository:pay", type=NodeType.APPLICATION, name="x", confidence=0.9, source="scanner:k8s")
    e = Edge(type=EdgeType.DEPLOYED_AS, src=n.id, dst="deployment:pay", confidence=0.9, source="scanner:k8s")
    assert e.id == edge_id(EdgeType.DEPLOYED_AS, n.id, "deployment:pay")
    CodeFact(repo_id="repository:r", kind="symbol", key="a.b", confidence=0.9, source="scanner:treesitter")


def test_skill_chain_order():
    c = SkillChain(app_skill="app", category_skill="cat", subtype_skill="sub", edge_params={"k": 1})
    assert [k for k, _ in c.ordered()] == ["app", "category", "subtype", "edge_params"]
    assert [k for k, _ in SkillChain(category_skill="c", subtype_skill="s").ordered()][0] == "category"


def test_api_health_and_discovery():
    from constellation.api.app import create_app

    r = TestClient(create_app()).get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
