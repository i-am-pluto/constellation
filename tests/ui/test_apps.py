from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import graph as graph_router
from constellation.api.routers import pages_apps
from constellation.connectors.registry import Registry
from constellation.graph.models import Edge, Node
from constellation.harness.onboarding.jobs import Job


class FakeService:
    def __init__(self, nodes, edges):
        self.nodes = {n.id: n for n in nodes}
        self.edges = edges

    def get_node(self, i):
        return self.nodes.get(i)

    def list_nodes(self, *, type=None, min_conf=0.0, limit=1000, offset=0):
        return [n for n in self.nodes.values() if type is None or n.type == type]

    def list_edges(self, *, type=None, src=None, dst=None, min_conf=0.0, limit=1000, offset=0):
        return [e for e in self.edges if (src is None or e.src == src) and (dst is None or e.dst == dst)]


def N(i, conf=0.9, **kw):
    t, k = i.split(":")
    return Node(id=i, type=t, name=k, confidence=conf, source="scanner:t",
                last_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc), **kw)


def E(t, s, d, conf=0.9, **props):
    return Edge(type=t, src=s, dst=d, confidence=conf, source="scanner:t", props=props,
                last_verified_at=datetime(2026, 12, 2, tzinfo=timezone.utc))


PLUGIN_SRC = """
from constellation.connectors.plugins.communication.webhook.plugin import WebhookPlugin as _Base


class P(_Base):
    category = "communication"
    subtype = "{sub}"
"""


@pytest.fixture(scope="module")
def temp_registry(tmp_path_factory):
    """Temp plugin dir: communication/guessed (unverified, notes set) and communication/solid (verified)."""
    root = tmp_path_factory.mktemp("plugins")
    for sub, verified, notes in (("guessed", False, "tool names are assumed"), ("solid", True, "covered by tests")):
        d = root / "communication" / sub
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(PLUGIN_SRC.format(sub=sub))
        (d / "verification.json").write_text(f'{{"verified": {str(verified).lower()}, "notes": "{notes}"}}')
    return Registry(plugins_dir=root, use_entry_points=False).discover()


class FakeJobs:
    def __init__(self, jobs=(), fail=False):
        self.jobs, self.fail = list(jobs), fail

    def list(self, application_id=None, limit=50):
        if self.fail:
            raise RuntimeError("db down")
        return [j for j in self.jobs if j.subject_id == application_id][:limit]


class BrokenService(FakeService):
    def list_nodes(self, **kw):
        raise RuntimeError("graph down")

    def get_node(self, i):
        raise RuntimeError("graph down")


def client(nodes, edges, registry=None, jobs=None, service=None):
    app = create_app()
    app.dependency_overrides[graph_router.get_graph_service] = lambda: (service or FakeService(nodes, edges))
    if registry is not None:
        app.dependency_overrides[graph_router.get_registry] = lambda: registry
    app.dependency_overrides[pages_apps.get_app_jobs] = lambda: jobs
    return TestClient(app)


FULL = (
    [N("application:pay"), N("application:bare"), N("repository:mono"), N("party:team-a", props={"kind": "team"}),
     N("deployment:pay-prod"), N("connector:logs1", conf=0.4), N("connector:pager")],
    [E("contains", "repository:mono", "application:pay"), E("owned_by", "application:pay", "party:team-a"),
     E("deployed_as", "application:pay", "deployment:pay-prod"),
     E("logs_in", "application:pay", "connector:logs1", conf=0.4, index="pay-*", namespace="prod"),
     E("alerts_to", "application:pay", "connector:pager", routing_key="pay-oncall")],
)


def test_nav_and_htmx_static():
    c = client(*FULL)
    html = c.get("/apps").text
    for label in ("Applications", "Graph", "Questions", "Board"):
        assert label in html
    r = c.get("/static/js/htmx.min.js")
    assert r.status_code == 200 and len(r.content) > 1000


def test_list_summary_and_gaps():
    html = client(*FULL).get("/apps").text
    assert "/apps/application:pay" in html and "/apps/application:bare" in html
    assert "(repository, owner, deployment, logs connector, alerting connector)" in html  # bare: 5 gaps
    assert 'href="/onboard"' in html and "Onboard an application" in html and "btn-primary" in html
    assert '<span class="badge low">' in html  # pay has low-confidence items


def test_list_empty():
    h = client([], []).get("/apps").text
    assert "No applications onboarded" in h and "state-empty" in h and "Onboard an application button" in h  # D-12: wording no longer inlines the button label as a sentence


def test_list_error_state_when_graph_fails():
    r = client([], [], service=BrokenService([], [])).get("/apps")
    assert r.status_code == 503
    assert "state-error" in r.text and "Could not load applications" in r.text and "Reload" in r.text
    assert "No applications onboarded" not in r.text


def test_detail_error_state_when_graph_fails():
    r = client([], [], service=BrokenService([], [])).get("/apps/application:pay")
    assert r.status_code == 503 and "state-error" in r.text and "Could not load this application" in r.text


def test_detail_sections_scope_and_low_highlight():
    r = client(*FULL).get("/apps/application:pay")
    assert r.status_code == 200
    h = r.text
    for s in ("mono", "team-a", "pay-prod", "logs1", "pager"):
        assert s in h
    assert "index=pay-*, namespace=prod" in h and "routing_key=pay-oncall" in h
    assert "2026-12-02" in h
    assert '<tr class="low">' in h and h.count('<tr class="low">') == 1
    assert "Gaps:" not in h
    assert 'href="/onboard?app=application:pay"' in h and "Re-scan / ask me questions" in h
    assert "state-loading" in h and "/fragments/apps/session?app_id=application%3Apay" in h


def test_detail_gaps_and_404():
    c = client(*FULL)
    h = c.get("/apps/application:bare").text
    assert "Gaps:" in h and 'href="/graph?root=application%3Abare"' in h
    for g in ("repository", "owner", "deployment", "logs connector", "alerting connector"):
        assert f">{g}</a>" in h
    assert "No repository linked" in h and "state-empty" in h
    assert c.get("/apps/application:nope").status_code == 404
    assert c.get("/apps/repository:mono").status_code == 404


def _conn_graph(sub):
    nodes = [N("application:pay"), N("connector:c1", props={"category": "communication", "subtype": sub})]
    return nodes, [E("notifies_via", "application:pay", "connector:c1")]


def test_unverified_badge_for_guessed_plugin_only(temp_registry):
    h = client(*_conn_graph("guessed"), registry=temp_registry).get("/apps/application:pay").text
    assert ">unverified<" in h and 'title="tool names are assumed"' in h
    h = client(*_conn_graph("solid"), registry=temp_registry).get("/apps/application:pay").text
    assert "c1" in h and "unverified" not in h


def test_unverified_badge_for_real_guessed_plugin():
    nodes = [N("application:pay"), N("connector:s", props={"category": "communication", "subtype": "slack"}),
             N("connector:w", props={"category": "communication", "subtype": "webhook"})]
    edges = [E("notifies_via", "application:pay", "connector:s"), E("notifies_via", "application:pay", "connector:w")]
    h = client(nodes, edges).get("/apps/application:pay").text
    assert h.count(">unverified<") == 1  # slack guessed, webhook verified


def test_unknown_plugin_is_unverified(temp_registry):
    nodes = [N("application:pay"), N("connector:x", props={"category": "nope", "subtype": "none"})]
    h = client(nodes, [E("notifies_via", "application:pay", "connector:x")], registry=temp_registry).get(
        "/apps/application:pay").text
    assert ">unverified<" in h and "not installed" in h


def _job(status, jid="sess-1"):
    return Job(id=jid, status=status, subject_id="application:pay", updated_at=datetime(2026, 12, 3, tzinfo=timezone.utc))


def test_session_fragment_latest_status_and_link():
    c = client(*FULL, jobs=FakeJobs([_job("waiting_for_user")]))
    h = c.get("/fragments/apps/session", params={"app_id": "application:pay"}).text
    assert "waiting_for_user" in h and 'href="/jobs/sess-1"' in h and "badge low" in h


def test_session_fragment_empty_and_error():
    h = client(*FULL, jobs=FakeJobs()).get("/fragments/apps/session", params={"app_id": "application:pay"}).text
    assert "No onboarding session yet" in h and "/onboard?app=application:pay" in h
    h = client(*FULL, jobs=FakeJobs(fail=True)).get("/fragments/apps/session", params={"app_id": "application:pay"}).text
    assert "state-error" in h and "Could not load the latest session" in h
