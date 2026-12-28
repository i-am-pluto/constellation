"""Node and edge types are data in the database, so a deployment can add its own without a code change."""

from __future__ import annotations

import psycopg
import pytest

from constellation.graph.model.models import Edge, EdgeType, Node
from constellation.graph.model.exceptions import GraphValidationError

SCANNER = "scanner:test"


@pytest.fixture
def custom_type(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("INSERT INTO node_types (name, description) VALUES ('service_bus', 'a message bus')"
                     " ON CONFLICT DO NOTHING")
    yield "service_bus"
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DELETE FROM nodes WHERE type = 'service_bus'")
        conn.execute("DELETE FROM node_types WHERE name = 'service_bus'")


def test_custom_node_type_insertable(svc, custom_type):
    node = svc.upsert_node(Node(id="service_bus:orders", type=custom_type, name="orders", confidence=0.9,
                                source=SCANNER), actor=SCANNER)
    assert node.type == "service_bus"
    assert svc.get_node("service_bus:orders").type == "service_bus"


def test_unknown_node_type_rejected(svc):
    with pytest.raises(ValueError, match="no_such_type"):
        svc.upsert_node(Node(id="no_such_type:x", type="no_such_type", name="x", confidence=0.9, source=SCANNER),
                        actor=SCANNER)


def test_builtin_constants_still_compare_equal(svc):
    node = svc.upsert_node(Node(id="application:a", type="application", name="a", confidence=0.9, source=SCANNER),
                           actor=SCANNER)
    assert node.type == "application"


def test_edge_category_mapping(svc):
    categories = {t.name: t.category for t in svc.type_registry().edge_types}
    assert {k: categories[k] for k in ("documented_in", "notifies_via", "logs_in", "alerts_to", "tracked_in",
                                        "costs_in", "hosted_in", "observed_in")} == {
        "documented_in": "docs", "notifies_via": "comms", "logs_in": "logs", "alerts_to": "alerts",
        "tracked_in": "tracking", "costs_in": "cost", "hosted_in": "source", "observed_in": "runtime"}
    assert categories["owned_by"] is None


def test_registry_lists_node_types_and_pairs(svc):
    registry = svc.type_registry()
    assert "application" in registry.node_types and "connector" in registry.node_types
    owned = next(t for t in registry.edge_types if t.name == "owned_by")
    assert ("application", "party") in owned.pairs


def _app_and_connector(svc):
    for nid, typ in (("application:pay", "application"), ("connector:notion", "connector")):
        svc.upsert_node(Node(id=nid, type=typ, name=nid.split(":")[1], confidence=0.9, source=SCANNER), actor=SCANNER)


def test_connection_info_roundtrip(svc):
    _app_and_connector(svc)
    edge = svc.upsert_edge(Edge(type=EdgeType.DOCUMENTED_IN, src="application:pay", dst="connector:notion",
                                confidence=0.9, source=SCANNER), actor=SCANNER)
    assert edge.connection_info == ""
    text = "---\nworkspace: acme\nroot_pages: [abc123]\n---\nDocs live under the Payments page."
    svc.set_connection_info(edge.id, text, actor="user:me")
    assert svc.get_edge(edge.id).connection_info == text
    assert svc.events(target_id=edge.id)[-1].actor == "user:me"


def test_connection_info_unknown_edge(svc):
    with pytest.raises(KeyError):
        svc.set_connection_info("documented_in:application:nope>connector:nope", "x", actor="user:me")


def test_unknown_edge_type_still_rejected(svc):
    _app_and_connector(svc)
    with pytest.raises(GraphValidationError):
        svc.upsert_edge(Edge(type="teleports_to", src="application:pay", dst="connector:notion", confidence=0.9,
                             source=SCANNER), actor=SCANNER)


def test_rescan_keeps_connection_info(svc):
    """A scanner that re-sees the edge with new props must not erase the note a person wrote."""
    _app_and_connector(svc)
    edge = svc.upsert_edge(Edge(type=EdgeType.DOCUMENTED_IN, src="application:pay", dst="connector:notion",
                                confidence=0.6, source=SCANNER), actor=SCANNER)
    svc.set_connection_info(edge.id, "root page abc123", actor="user:me")
    svc.upsert_edge(Edge(type=EdgeType.DOCUMENTED_IN, src="application:pay", dst="connector:notion",
                         confidence=0.7, source=SCANNER, props={"space": "PAY"}), actor=SCANNER)
    after = svc.get_edge(edge.id)
    assert after.props == {"space": "PAY"} and after.connection_info == "root page abc123"


def test_user_rewrite_of_edge_keeps_connection_info(svc):
    _app_and_connector(svc)
    edge = svc.upsert_edge(Edge(type=EdgeType.DOCUMENTED_IN, src="application:pay", dst="connector:notion",
                                confidence=0.6, source=SCANNER), actor=SCANNER)
    svc.set_connection_info(edge.id, "root page abc123", actor="user:me")
    svc.upsert_edge(Edge(type=EdgeType.DOCUMENTED_IN, src="application:pay", dst="connector:notion",
                         confidence=1.0, source="user:me"), actor="user:me")
    assert svc.get_edge(edge.id).connection_info == "root page abc123"
