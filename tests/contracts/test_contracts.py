from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import constellation
from constellation.graph.model.edge_type_registry import EDGE_TYPE_REGISTRY
from constellation.graph.model.models import (
    CodeFact, Edge, EdgeType, Node, NodeType, edge_id, source_rank,
)

ROOT = Path(constellation.__file__).parent


def test_edge_registry_complete():
    assert len(EdgeType) == 19
    assert set(EDGE_TYPE_REGISTRY) == set(EdgeType)
    assert all(s.allowed for s in EDGE_TYPE_REGISTRY.values())
    assert EDGE_TYPE_REGISTRY[EdgeType.ROUTES_TO].allows(NodeType.CONNECTOR, NodeType.CONNECTOR)


def test_node_types():
    assert {t.value for t in NodeType} == {
        "application", "repository", "deployment", "connector", "party", "task", "document", "interface"}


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


def test_api_health_and_discovery():
    from constellation.api.app import create_app

    r = TestClient(create_app()).get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
