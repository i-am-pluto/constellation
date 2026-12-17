"""Playwright tests for the graph pane component against a static harness page and a mocked /api/graph."""

import copy
import functools
import http.server
import json
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

pytestmark = pytest.mark.dev_ui

HERE = Path(__file__).resolve().parent
STATIC = HERE.parents[1] / "constellation/ui/static"
SHOTS = Path("/tmp/graph_pane_shots")


def _n(i, type_, conf=0.9, prov="scanner", **kw):
    d = {"id": i, "label": i.split(":")[1], "type": type_, "confidence": conf, "provenance": prov,
         "low_confidence": False, "locked": False, "tombstoned": False, "props": {}}
    d.update(kw)
    return {"data": d}


def _e(i, s, t, conf=0.9, **kw):
    d = {"id": i, "source": s, "target": t, "type": "depends_on", "confidence": conf, "provenance": "scanner",
         "low_confidence": False, "locked": False, "tombstoned": False, "props": {}}
    d.update(kw)
    return {"data": d}


def base_graph():
    return {
        "nodes": [_n("application:pay", "application", prov="user", locked=True),
                  _n("repository:pay-api", "repository"),
                  _n("deployment:pay-prod", "deployment", conf=0.55, prov="model"),
                  _n("connector:pay-db", "connector", conf=0.95, low_confidence=True),
                  _n("party:team-pay", "party", prov="user")],
        "edges": [_e("e1", "application:pay", "repository:pay-api"),
                  _e("e2", "application:pay", "deployment:pay-prod", conf=0.5),
                  _e("e3", "application:pay", "connector:pay-db"),
                  _e("e4", "application:pay", "party:team-pay")],
    }


@pytest.fixture(scope="module")
def server():
    class H(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path):
            path = path.split("?")[0]
            if path == "/harness.html":
                return str(HERE / "graph_pane_harness.html")
            if path.startswith("/static/"):
                return str(STATIC / path[len("/static/"):])
            return str(HERE / "nonexistent")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Mock:
    def __init__(self):
        self.graph = base_graph()
        self.status = 200
        self.calls = []


@pytest.fixture
def mock():
    return Mock()


@pytest.fixture
def page(browser, server, mock):
    pg = browser.new_page(viewport={"width": 1100, "height": 640})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))

    def handle(route):
        mock.calls.append(route.request.url)
        if mock.status != 200:
            return route.fulfill(status=mock.status, body="boom")
        route.fulfill(status=200, content_type="application/json", body=json.dumps(mock.graph))

    pg.route("**/api/graph*", handle)
    pg.goto(server + "/harness.html")
    yield pg
    assert errors == []
    pg.close()


def mount(page, **opts):
    page.evaluate("opts => { window.pane = GraphPane.mount(document.getElementById('pane'), opts); return window.pane.ready.then(() => 0); }",
                  {"appId": "application:pay", **opts})
    page.wait_for_function("document.querySelector('.gp-overlay').hidden || document.querySelector('.gp-overlay').dataset.state !== 'loading'")


def positions(page):
    return page.evaluate("Object.fromEntries(pane.cy.nodes().map(n => [n.id(), n.position()]))")


def test_mount_renders_five_nodes_and_request_shape(page, mock):
    mount(page)
    assert page.evaluate("pane.cy.nodes().length") == 5
    assert page.evaluate("pane.cy.edges().length") == 4
    assert "/api/graph?root=application%3Apay&depth=2" in mock.calls[0]
    assert page.evaluate("document.querySelector('.gp-overlay').hidden")
    SHOTS.mkdir(exist_ok=True)
    page.screenshot(path=str(SHOTS / "pane_default.png"))


def test_refresh_keeps_positions_and_adds_new_node(page, mock):
    mount(page)
    before = positions(page)
    g = copy.deepcopy(base_graph())
    g["nodes"][1]["data"]["confidence"] = 0.3  # repository now low
    g["nodes"].append(_n("task:fix-it", "task", prov="model"))
    g["edges"].append(_e("e5", "application:pay", "task:fix-it"))
    mock.graph = g
    page.evaluate("pane.refresh().then(() => 0)")
    page.wait_for_timeout(500)
    assert page.evaluate("pane.cy.nodes().length") == 6
    after = positions(page)
    for k, v in before.items():
        assert after[k] == pytest.approx(v), k
    assert "task:fix-it" in after
    assert page.evaluate("pane.cy.getElementById('repository:pay-api').data('confidence')") == 0.3
    assert page.evaluate("pane.cy.getElementById('repository:pay-api').hasClass('gp-low')")
    assert page.evaluate("pane.cy.getElementById('task:fix-it').style('opacity')") == "1"
    page.screenshot(path=str(SHOTS / "pane_after_refresh.png"))


def test_refresh_removes_vanished_and_hides_tombstoned(page, mock):
    mount(page)
    g = base_graph()
    g["nodes"] = [n for n in g["nodes"] if n["data"]["id"] != "party:team-pay"]
    g["edges"] = [e for e in g["edges"] if e["data"]["id"] != "e4"]
    g["nodes"][3]["data"]["tombstoned"] = True
    mock.graph = g
    page.evaluate("pane.refresh().then(() => 0)")
    page.wait_for_timeout(200)
    assert page.evaluate("pane.cy.nodes().length") == 4
    assert page.evaluate("pane.cy.getElementById('connector:pay-db').style('display')") == "none"


def test_focus_selects_and_calls_back(page):
    mount(page)
    page.evaluate("window.sel = []; pane.onSelect(d => sel.push(d.id))")
    assert page.evaluate("pane.focus('deployment:pay-prod')") is True
    assert page.evaluate("pane.cy.nodes(':selected').map(n => n.id())") == ["deployment:pay-prod"]
    assert page.evaluate("sel") == ["deployment:pay-prod"]
    assert page.evaluate("pane.focus('nope:nope')") is False
    page.wait_for_timeout(800)


def test_highlight_low_marks_exactly_the_low_ones(page):
    mount(page)
    low = lambda: page.evaluate("pane.cy.elements('.gp-low').map(e => e.id()).sort()")  # noqa: E731
    assert low() == ["connector:pay-db", "deployment:pay-prod", "e2"]
    page.evaluate("(pane.highlightLow(false), 0)")
    assert low() == []
    page.evaluate("(pane.highlightLow(), 0)")
    assert low() == ["connector:pay-db", "deployment:pay-prod", "e2"]
    page.evaluate("(pane.highlightLow(0.6), 0)")
    assert low() == ["connector:pay-db", "deployment:pay-prod", "e2"]  # 0.55 and 0.5 are below 0.6
    page.evaluate("(pane.highlightLow(0.52), 0)")
    assert low() == ["connector:pay-db", "e2"]  # flagged node stays low, 0.55 no longer, 0.5 edge still
    assert page.evaluate("pane.cy.getElementById('deployment:pay-prod').style('border-color')") != \
        page.evaluate("pane.cy.getElementById('connector:pay-db').style('border-color')")


def test_tooltip_on_hover(page):
    mount(page)
    page.evaluate("pane.cy.getElementById('deployment:pay-prod').emit('mouseover'), 0")
    tip = page.locator(".gp-tip")
    assert tip.is_visible()
    text = tip.inner_text()
    assert "pay-prod" in text and "deployment" in text and "0.55" in text and "model" in text
    assert tip.locator(".badge.low").count() == 1
    page.screenshot(path=str(SHOTS / "pane_tooltip.png"))
    page.evaluate("pane.cy.getElementById('deployment:pay-prod').emit('mouseout'), 0")
    assert not tip.is_visible()


def test_empty_state(page, mock):
    mock.graph = {"nodes": [], "edges": []}
    mount(page)
    box = page.locator(".gp-overlay .state-empty")
    assert box.is_visible() and "Nothing on the graph yet" in box.inner_text()
    page.screenshot(path=str(SHOTS / "pane_empty.png"))


def test_error_state_and_retry(page, mock):
    mock.status = 500
    mount(page)
    box = page.locator(".gp-overlay .state-error")
    assert box.is_visible() and "Could not load the graph" in box.inner_text()
    page.screenshot(path=str(SHOTS / "pane_error.png"))
    mock.status = 200
    box.get_by_role("button", name="Retry").click()
    page.wait_for_function("document.querySelector('.gp-overlay').hidden")
    assert page.evaluate("pane.cy.nodes().length") == 5


def test_loading_overlay_shown_while_fetching(page, mock, server):
    page.unroute("**/api/graph*")
    held = {}

    def slow(route):
        held["route"] = route

    page.route("**/api/graph*", slow)
    page.evaluate("opts => { window.pane = GraphPane.mount(document.getElementById('pane'), opts); }", {"appId": "application:pay"})
    box = page.locator(".gp-overlay .state-loading")
    box.wait_for(state="visible")
    assert "Loading graph" in box.inner_text()
    page.wait_for_function("true")
    held["route"].fulfill(status=200, content_type="application/json", body=json.dumps(mock.graph))
    page.wait_for_function("document.querySelector('.gp-overlay').hidden")
