from __future__ import annotations

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.graph.scanners.backstage import routes as backstage_routes
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.graph.scanners.backstage.generate import generate_catalog_info
from constellation.graph.scanners.backstage.parse import parse_catalog

SRC = "scanner:test"


class FakeGraph:
    def __init__(self, nodes, edges):
        self.nodes = {n.id: n for n in nodes}
        self.edges = edges

    def get_node(self, i):
        return self.nodes.get(i)

    def neighbors(self, node_id, *, edge_types=None, direction="both", min_conf=0.0):
        out = []
        for e in self.edges:
            if edge_types and e.type not in edge_types:
                continue
            if direction in ("out", "both") and e.src == node_id:
                out.append((e, self.nodes[e.dst]))
            if direction in ("in", "both") and e.dst == node_id:
                out.append((e, self.nodes[e.src]))
        return out


def N(id_, type_, conf=0.9, **props):
    return Node(id=id_, type=type_, name=id_.split(":", 1)[1].split("/")[-1], props=props, confidence=conf, source=SRC)


def E(t, s, d, conf=0.9, **props):
    return Edge(type=t, src=s, dst=d, confidence=conf, source=SRC, props=props)


def graph():
    nodes = [
        N("application:payments-api", NodeType.APPLICATION, type="service", lifecycle="production",
          description="Fake payments", tags=["java"], system="billing",
          annotations={"example.com/custom": "keepme", "pagerduty.com/integration-key": "[redacted]"}),
        N("application:ledger", NodeType.APPLICATION), N("application:resource/orders-db", NodeType.APPLICATION),
        N("application:api/ledger-api", NodeType.APPLICATION), N("application:api/payments-rest", NodeType.APPLICATION),
        N("repository:demo", NodeType.REPOSITORY),
        N("party:team-a", NodeType.PARTY, kind="team"),
        N("connector:jira", NodeType.CONNECTOR, 0.7, category="tracking", subtype="jira"),
        N("connector:github", NodeType.CONNECTOR, 0.7, category="source", subtype="github"),
    ]
    a = "application:payments-api"
    edges = [
        E(EdgeType.CONTAINS, "repository:demo", a),
        E(EdgeType.OWNED_BY, a, "party:team-a"),
        E(EdgeType.DEPENDS_ON, a, "application:ledger"),
        E(EdgeType.DEPENDS_ON, a, "application:resource/orders-db", 0.5),
        E(EdgeType.DEPENDS_ON, a, "application:api/ledger-api", via="consumesApis"),
        E(EdgeType.CALLED_BY, a, "application:api/payments-rest", via="providesApis"),
        E(EdgeType.TRACKED_IN, a, "connector:jira", 0.7, scope={"project_key": "PAY"}),
        E(EdgeType.HOSTED_IN, "repository:demo", "connector:github", 0.7, scope={"project_slug": "example-org/payments-api"}),
    ]
    return FakeGraph(nodes, edges)


def test_yaml_valid_and_low_confidence_commented():
    text = generate_catalog_info(graph(), "application:payments-api")
    doc = yaml.safe_load(text)
    assert doc["kind"] == "Component" and doc["spec"]["owner"] == "group:default/team-a"
    assert doc["metadata"]["annotations"]["jira/project-key"] == "PAY"
    assert "pagerduty.com/integration-key" not in text
    lines = text.splitlines()
    assert any("orders-db" in l and "low confidence (0.50)" in l for l in lines)
    assert any("jira/project-key" in l and "low confidence (0.70)" in l for l in lines)
    assert not any("ledger" in l and "low confidence" in l and "api" not in l for l in lines)


def test_round_trip_with_parser():
    r = parse_catalog(generate_catalog_info(graph(), "application:payments-api"), "catalog-info.yaml", "repository:demo")
    nodes = {n.id: n for n in r.nodes}
    edges = {e.id for e in r.edges}
    app = nodes["application:payments-api"]
    assert app.props["lifecycle"] == "production" and app.props["system"] == "billing"
    assert app.props["annotations"]["example.com/custom"] == "keepme"
    a = "application:payments-api"
    assert f"owned_by:{a}>party:team-a" in edges
    for dst in ("application:ledger", "application:resource/orders-db", "application:api/ledger-api"):
        assert f"depends_on:{a}>{dst}" in edges
    assert f"called_by:{a}>application:api/payments-rest" in edges
    assert f"tracked_in:{a}>connector:jira" in edges
    assert "hosted_in:repository:demo>connector:github" in edges


def test_missing_owner_and_non_application():
    g = FakeGraph([N("application:x", NodeType.APPLICATION), N("repository:r", NodeType.REPOSITORY)], [])
    t = generate_catalog_info(g, "application:x")
    assert "TODO: no owner" in t and "default, not in graph" in t
    assert generate_catalog_info(g, "repository:r") is None and generate_catalog_info(g, "application:nope") is None


def client(tmp_path, root=True):
    app = FastAPI()
    app.include_router(backstage_routes.router)
    app.dependency_overrides[get_graph_service] = lambda: graph()
    if root:
        app.state.backstage_repo_root = tmp_path
    return TestClient(app)


def test_route_draft(tmp_path):
    c = client(tmp_path)
    r = c.get("/api/backstage/draft", params={"application_id": "application:payments-api"})
    assert r.status_code == 200 and "kind: Component" in r.text
    assert c.get("/api/backstage/draft", params={"application_id": "application:nope"}).status_code == 404
    assert not list(tmp_path.iterdir())


def test_write_guards(tmp_path):
    body = {"application_id": "application:payments-api"}
    c = client(tmp_path)
    assert c.post("/api/backstage/write", json=body).status_code == 400  # no confirm
    assert not list(tmp_path.iterdir())
    assert client(tmp_path, root=False).post("/api/backstage/write", json=body | {"confirm": True}).status_code == 403
    for bad in ("../escape.yaml", "/etc/x.yaml", "a/../../escape.yaml", "notyaml.txt"):
        assert c.post("/api/backstage/write", json=body | {"confirm": True, "path": bad}).status_code == 403, bad
    (tmp_path / "link").symlink_to(tmp_path.parent)
    assert c.post("/api/backstage/write", json=body | {"confirm": True, "path": "link/x.yaml"}).status_code == 403
    assert not (tmp_path.parent / "x.yaml").exists()


def test_write_ok_and_no_clobber(tmp_path):
    c = client(tmp_path)
    body = {"application_id": "application:payments-api", "confirm": True, "path": "svc/catalog-info.yaml"}
    r = c.post("/api/backstage/write", json=body)
    assert r.status_code == 200 and r.json()["written"] == "svc/catalog-info.yaml"
    assert yaml.safe_load((tmp_path / "svc/catalog-info.yaml").read_text())["kind"] == "Component"
    assert c.post("/api/backstage/write", json=body).status_code == 409
    assert c.post("/api/backstage/write", json=body | {"overwrite": True}).status_code == 200
