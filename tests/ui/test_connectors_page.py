from datetime import datetime, timezone

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import graph as graph_router
from constellation.connectors.registry import default_registry
from constellation.graph.models import Edge, Node

CALLOUT = "Unverified plugins were built from assumptions about the service and have not been checked against it."
WHEN = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Plug:
    def __init__(self, category, subtype, verified, notes="", checked_on=None):
        self.d = {"category": category, "subtype": subtype, "verified": verified, "checked_on": checked_on,
                  "verification_notes": notes}

    def as_data(self):
        return self.d


class Cat:
    def __init__(self, name):
        self.name = name


class FakeRegistry:
    def __init__(self, categories, plugins, errors=()):
        self._c, self._p, self.errors = [Cat(c) for c in categories], plugins, list(errors)

    def categories(self):
        return self._c

    def plugins(self, category=None):
        return [p for p in self._p if category in (None, p.d["category"])]


class FakeGraph:
    def __init__(self, nodes=(), edges=(), fail=False):
        self.nodes, self.edges, self.fail = list(nodes), list(edges), fail

    def list_nodes(self, *, type=None, min_conf=0.0, limit=1000, offset=0):
        if self.fail:
            raise RuntimeError("db down")
        return [n for n in self.nodes if type is None or n.type == type]

    def list_edges(self, *, type=None, src=None, dst=None, min_conf=0.0, limit=1000, offset=0):
        return [e for e in self.edges if (dst is None or e.dst == dst)]


def conn(i, category, subtype):
    return Node(id=i, type="connector", name=subtype, confidence=0.9, source="scanner:t",
                props={"category": category, "subtype": subtype}, last_verified_at=WHEN)


def uses(app, c):
    return Edge(type="logs_in", src=app, dst=c, confidence=0.9, source="scanner:t", last_verified_at=WHEN)


def client(reg, graph=None):
    app = create_app()
    app.dependency_overrides[graph_router.get_registry] = lambda: reg
    app.dependency_overrides[graph_router.get_graph_service] = lambda: graph or FakeGraph()
    return TestClient(app)


MIXED = FakeRegistry(["logs", "chat", "idle"], [
    Plug("logs", "goodlog", True, "recorded from the real host", "2026-12-17"),
    Plug("chat", "guesschat", False, "shapes assumed, not observed")])


def test_verified_and_unverified_chips_and_callout():
    g = FakeGraph([conn("connector:l1", "logs", "goodlog"), conn("connector:l2", "logs", "goodlog")],
                  [uses("application:a", "connector:l1"), uses("application:b", "connector:l2"),
                   uses("application:a", "connector:l2")])
    r = client(MIXED, g).get("/connectors")
    assert r.status_code == 200
    html = r.text
    assert "badge status-verified" in html and "verified 2026-12-17" in html
    assert "badge status-unverified" in html and ">unverified<" in html
    assert "recorded from the real host" in html and "shapes assumed, not observed" in html
    assert CALLOUT in html
    assert "No plugins in this category yet." in html
    row = html.split('data-subtype="goodlog"')[1].split("</tr>")[0]
    assert '<td class="right">2</td>' in row  # apps a and b, a counted once
    assert '<td class="right">0</td>' in html.split('data-subtype="guesschat"')[1].split("</tr>")[0]


def test_no_callout_when_all_verified():
    reg = FakeRegistry(["logs"], [Plug("logs", "goodlog", True, "ok", "2026-12-17")])
    html = client(reg).get("/connectors").text
    assert CALLOUT not in html
    assert "status-unverified" not in html and "status-verified" in html


def test_empty_state():
    html = client(FakeRegistry([], [])).get("/connectors").text
    assert "No plugins found" in html and "state-empty" in html
    assert CALLOUT not in html


def test_error_state():
    r = client(MIXED, FakeGraph(fail=True)).get("/connectors")
    assert r.status_code == 503
    assert "Could not load connectors" in r.text and "state-error" in r.text and "Refresh" in r.text


def test_loading_state_and_refresh_partial():
    c = client(MIXED)
    page = c.get("/connectors").text
    assert "state-loading" in page and "Loading connectors" in page and 'hx-get="/connectors/table"' in page
    part = c.get("/connectors/table")
    assert part.status_code == 200 and "<html" not in part.text and "guesschat" in part.text


def test_real_registry_guessed_plugins_unverified_and_chips_match_records():
    reg = default_registry()
    html = client(reg).get("/connectors").text
    for sub in ("slack", "opensearch", "kubectl", "gitlab"):
        row = html.split(f'data-subtype="{sub}"')[1].split("</tr>")[0]
        assert "status-unverified" in row, sub
    for p in reg.plugins():
        row = html.split(f'data-subtype="{p.subtype}"')[1].split("</tr>")[0]
        assert ("status-verified" in row) == p.as_data()["verified"], p.subtype
    assert CALLOUT in html
