import os
from urllib.parse import quote

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.api.routers import graph as graph_router
from constellation.graph.migrate import run_migrations
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore

DB_URL = os.environ.get(
    "GRAPH_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55433/constellation_test",
)
TOKEN = "test-agent-token"


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setenv(graph_router.AGENT_TOKEN_ENV, TOKEN)
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    svc = GraphService(PostgresGraphStore(db_url))
    app = FastAPI()
    app.include_router(graph_router.router)
    app.dependency_overrides[graph_router.get_graph_service] = lambda: svc
    return TestClient(app)


AGENT = {"X-Agent-Token": TOKEN}


def node(c, id_, **kw):
    body = {"id": id_, "type": id_.split(":")[0], "name": id_.split(":")[1], **kw}
    return c.post("/api/nodes", json=body)


def test_node_crud_user_write_locks(client):
    r = node(client, "application:pay", props={"language": "java"}, confidence=0.2)
    assert r.status_code == 201
    j = r.json()
    assert j["confidence"] == 1.0 and j["locked"] and j["source"] == "user:local"
    assert client.get("/api/nodes/application:pay").json()["props"] == {"language": "java"}
    assert [n["id"] for n in client.get("/api/nodes", params={"type": "application"}).json()] == ["application:pay"]
    p = client.patch("/api/nodes/application:pay", json={"props": {"team": "x"}}, headers={"X-User-Id": "bob"})
    assert p.json()["props"] == {"language": "java", "team": "x"} and p.json()["source"] == "user:bob"
    assert client.get("/api/nodes/application:nope").status_code == 404
    assert client.patch("/api/nodes/application:nope", json={}).status_code == 404


def test_node_validation(client):
    assert client.post("/api/nodes", json={"id": "repository:x", "type": "application", "name": "x"}).status_code == 422
    assert client.post("/api/nodes", json={"id": "application:x", "type": "bogus", "name": "x"}).status_code == 422


def test_source_requires_agent_token(client):
    body = {"id": "application:a", "type": "application", "name": "a", "confidence": 0.9, "source": "scanner:k8s"}
    assert client.post("/api/nodes", json=body).status_code == 403
    assert client.post("/api/nodes", json=body, headers={"X-Agent-Token": "wrong"}).status_code == 403
    r = client.post("/api/nodes", json=body, headers=AGENT)
    assert r.status_code == 201 and r.json()["source"] == "scanner:k8s" and not r.json()["locked"]


def test_agent_cannot_overwrite_user_fact(client):
    node(client, "application:a", props={"v": 1})
    r = client.post("/api/nodes", headers=AGENT, json={
        "id": "application:a", "type": "application", "name": "a", "props": {"v": 2},
        "confidence": 0.9, "source": "scanner:k8s"})
    assert r.json()["props"] == {"v": 1} and r.json()["source"] == "user:local"


def test_delete_tombstones_and_blocks_rescan(client):
    node(client, "application:a")
    r = client.delete("/api/nodes/application:a")
    assert r.status_code == 200 and r.json()["tombstoned"] is True
    assert client.get("/api/nodes/application:a").status_code == 404
    assert client.get("/api/nodes").json() == []
    client.post("/api/nodes", headers=AGENT, json={
        "id": "application:a", "type": "application", "name": "a", "confidence": 0.9, "source": "scanner:k8s"})
    assert client.get("/api/nodes/application:a").status_code == 404
    assert client.delete("/api/nodes/application:zzz").status_code == 404


def test_edge_crud(client):
    node(client, "application:a")
    node(client, "application:b")
    node(client, "party:t", props={"kind": "team"})
    r = client.post("/api/edges", json={"type": "depends_on", "src": "application:a", "dst": "application:b"})
    assert r.status_code == 201
    eid = r.json()["id"]
    assert eid == "depends_on:application:a>application:b" and r.json()["locked"]
    assert client.get(f"/api/edges/{eid}").json()["dst"] == "application:b"
    assert client.get("/api/edges", params={"src": "application:a"}).json()[0]["id"] == eid
    p = client.patch(f"/api/edges/{eid}", json={"props": {"via": "http"}})
    assert p.json()["props"] == {"via": "http"}
    # invalid pair and missing endpoint -> 422
    assert client.post("/api/edges", json={"type": "deployed_as", "src": "application:a", "dst": "application:b"}).status_code == 422
    assert client.post("/api/edges", json={"type": "depends_on", "src": "application:a", "dst": "application:zz"}).status_code == 422
    d = client.delete(f"/api/edges/{quote(eid, safe=':>')}")
    assert d.status_code == 200 and d.json()["tombstoned"] is True
    assert client.get(f"/api/edges/{eid}").status_code == 404
    assert client.delete(f"/api/edges/{eid}x").status_code == 404


def seed_graph(client):
    node(client, "application:a")
    node(client, "application:b")
    node(client, "application:c")
    node(client, "connector:logs", props={"category": "logs_search"})
    client.post("/api/edges", json={"type": "depends_on", "src": "application:a", "dst": "application:b"})
    client.post("/api/edges", json={"type": "depends_on", "src": "application:b", "dst": "application:c"})
    client.post("/api/edges", headers=AGENT, json={
        "type": "logs_in", "src": "application:a", "dst": "connector:logs", "confidence": 0.4, "source": "model:m1"})


def test_graph_cytoscape_shape_and_flags(client):
    seed_graph(client)
    g = client.get("/api/graph", params={"root": "application:a", "depth": 1}).json()
    ids = {n["data"]["id"] for n in g["nodes"]}
    assert ids == {"application:a", "application:b", "connector:logs"}
    a = next(n["data"] for n in g["nodes"] if n["data"]["id"] == "application:a")
    assert a["label"] == "a" and a["type"] == "application" and a["locked"] and not a["low_confidence"]
    assert a["provenance"] == "user:local" and a["last_verified_at"]
    logs = next(e["data"] for e in g["edges"] if e["data"]["type"] == "logs_in")
    assert logs["source"] == "application:a" and logs["target"] == "connector:logs"
    assert logs["low_confidence"] is True and logs["provenance"] == "model:m1" and logs["confidence"] == 0.4


def test_graph_depth_min_conf_and_whole(client):
    seed_graph(client)
    d2 = client.get("/api/graph", params={"root": "application:a", "depth": 2}).json()
    assert "application:c" in {n["data"]["id"] for n in d2["nodes"]}
    hi = client.get("/api/graph", params={"root": "application:a", "depth": 2, "min_conf": 0.9}).json()
    assert "connector:logs" not in {n["data"]["id"] for n in hi["nodes"]}
    whole = client.get("/api/graph").json()
    assert len(whole["nodes"]) == 4 and len(whole["edges"]) == 3
    assert client.get("/api/graph", params={"root": "application:nope"}).status_code == 404
    assert client.get("/api/graph", params={"min_conf": 2}).status_code == 422


def test_neighborhood(client):
    seed_graph(client)
    g = client.get("/api/applications/application:b/neighborhood").json()
    assert {n["data"]["id"] for n in g["nodes"]} == {"application:a", "application:b", "application:c"}
    assert client.get("/api/applications/connector:logs/neighborhood").status_code == 404
    assert client.get("/api/applications/application:nope/neighborhood").status_code == 404


def test_connectors_registry(client):
    cats = client.get("/api/connectors/categories").json()
    names = {c["name"] for c in cats}
    assert {"communication", "logs_search", "alerting"} <= names
    plugins = client.get("/api/connectors/plugins").json()
    assert {"category": "logs_search", "subtype": "opensearch"}.items() <= next(
        p for p in plugins if p["subtype"] == "opensearch").items()
    only = client.get("/api/connectors/plugins", params={"category": "communication"}).json()
    assert only and all(p["category"] == "communication" for p in only)


def test_types_route(client):
    body = client.get("/api/types").json()
    assert "application" in body["node_types"]
    docs = next(t for t in body["edge_types"] if t["name"] == "documented_in")
    assert docs["category"] == "docs" and ["application", "connector"] in docs["pairs"]


def test_search_route(client):
    seed_graph(client)
    node(client, "application:payments")
    hits = client.get("/api/search", params={"q": "pay"}).json()
    assert hits and all("pay" in (h["name"] + h["id"]).lower() for h in hits)
    assert client.get("/api/search", params={"q": "pay", "limit": 500}).status_code == 422


def test_connection_info_route(client):
    for nid, typ in (("application:pay", "application"), ("connector:notion", "connector")):
        client.post("/api/nodes", json={"id": nid, "type": typ, "name": nid.split(":")[1]})
    edge = client.post("/api/edges", json={"type": "documented_in", "src": "application:pay",
                                           "dst": "connector:notion"}).json()
    r = client.patch(f"/api/edges/{quote(edge['id'], safe='')}/connection-info", json={"text": "root page abc"})
    assert r.status_code == 200 and r.json()["connection_info"] == "root page abc"
    assert client.get(f"/api/edges/{quote(edge['id'], safe='')}").json()["connection_info"] == "root page abc"
    missing = quote("documented_in:application:x>connector:y", safe="")
    assert client.patch(f"/api/edges/{missing}/connection-info", json={"text": "x"}).status_code == 404
