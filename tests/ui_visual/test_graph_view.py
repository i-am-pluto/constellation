"""The shared graph view in a real browser: fcose layout, expand on click, neighbourhood-only loading on a large
graph, and the connection-info editor on an edge."""

from __future__ import annotations

import psycopg
import pytest

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType

pytestmark = pytest.mark.dev_ui
USER = "user:test"
PAY, LEDGER, CORE, LOGS = "application:pay", "application:ledger", "party:core", "connector:logs-opensearch"
LOGS_EDGE = f"logs_in:{PAY}>{LOGS}"


@pytest.fixture(scope="module")
def seeded(live):
    graph = live.graph
    for node_id, node_type in ((PAY, NodeType.APPLICATION), (LEDGER, NodeType.APPLICATION),
                               (CORE, NodeType.PARTY), (LOGS, NodeType.CONNECTOR)):
        props = {"kind": "team"} if node_type == NodeType.PARTY else {}
        graph.upsert_node(Node(id=node_id, type=node_type, name=node_id.split(":")[1], props=props,
                               confidence=1.0, source=USER), actor=USER)
    for edge_type, src, dst in ((EdgeType.DEPENDS_ON, PAY, LEDGER), (EdgeType.OWNED_BY, LEDGER, CORE),
                                (EdgeType.LOGS_IN, PAY, LOGS)):
        graph.upsert_edge(Edge(type=edge_type, src=src, dst=dst, confidence=1.0, source=USER), actor=USER)
    return live


def open_graph(page, base, query=""):
    page.goto(f"{base}/graph{query}")
    page.wait_for_function("window.cy && window.cy.scratch('gv-loaded')")


def tap(page, element_id):
    """Tap a node or edge as a click would; returns nothing (a Cytoscape collection cannot be serialized)."""
    page.evaluate("(id) => { window.cy.getElementById(id).emit('tap'); }", element_id)


def node_ids(page):
    return set(page.evaluate("window.cy.nodes().map(n => n.id())"))


def test_fcose_layout_active(seeded, ui_page):
    open_graph(ui_page, seeded.url, f"?root={PAY}")
    assert ui_page.evaluate("typeof cytoscape('layout', 'fcose')") == "function"
    assert ui_page.evaluate("window.cy.scratch('gv-layout')") == "fcose"
    assert ui_page.errors == []


def test_expand_on_click_adds_neighbours(seeded, ui_page):
    open_graph(ui_page, seeded.url, f"?root={PAY}&depth=1")
    assert LEDGER in node_ids(ui_page) and CORE not in node_ids(ui_page)
    tap(ui_page, LEDGER)
    ui_page.wait_for_function(f"window.cy.getElementById('{CORE}').nonempty()")
    assert {PAY, LEDGER, CORE} <= node_ids(ui_page)
    assert ui_page.locator(".gv-side").get_by_text(LEDGER).is_visible()


def test_edit_connection_info_persists(seeded, ui_page):
    open_graph(ui_page, seeded.url, f"?root={PAY}")
    tap(ui_page, LOGS_EDGE)
    editor = ui_page.locator(".gv-conn textarea")
    editor.fill("Index pattern: pay-*\nAsk #pay-oncall before changing alerts.")
    ui_page.locator(".gv-conn button", has_text="Save").click()
    ui_page.get_by_text("Saved").wait_for()
    assert seeded.graph.get_edge(LOGS_EDGE).connection_info.startswith("Index pattern: pay-*")
    ui_page.reload()
    ui_page.wait_for_function("window.cy && window.cy.scratch('gv-loaded')")
    tap(ui_page, LOGS_EDGE)
    assert ui_page.locator(".gv-conn textarea").input_value().startswith("Index pattern: pay-*")


def test_large_graph_loads_neighbourhood_only(seeded, ui_page):
    with psycopg.connect(seeded.db_url, autocommit=True) as conn:
        conn.execute("INSERT INTO nodes (id, type, name, confidence, source, last_verified_at)"
                     " SELECT 'application:bulk-' || i, 'application', 'bulk-' || i, 1.0, 'user:test', now()"
                     " FROM generate_series(1, 5000) AS i ON CONFLICT DO NOTHING")
    open_graph(ui_page, seeded.url)
    assert ui_page.evaluate("window.cy.elements().length") <= 200
    ui_page.locator(".gv-search").fill("bulk-4321")
    ui_page.locator(".gv-results button", has_text="bulk-4321").click()
    ui_page.wait_for_function("window.cy.getElementById('application:bulk-4321').selected()")
    assert ui_page.evaluate("window.cy.elements().length") <= 200
    assert ui_page.errors == []
