import time

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.agents.store import AgentStore
from constellation.api.routers import agents as agents_router
from constellation.api.routers import onboarding as router
from constellation.graph.models import EdgeType, NodeType
from constellation.harness.onboarding.tools import onboarding_registry
from constellation.harness.privacy import PrivacyGate
from constellation.harness.stub import StubRuntime, StubStep


@pytest.fixture(autouse=True)
def model_credentials(monkeypatch, tmp_path):
    """Layer 2 needs model access (T98); a fake key makes the check pass, the stub runtime never calls a model.
    Paths must sit under the repos root (T99), which is the test's tmp dir here."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path))


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "payments-checkout"
    (root / "backend").mkdir(parents=True)
    (root / "k8s").mkdir()
    (root / "backend" / "app.py").write_text(
        "import flask\n\nclass Checkout:\n    def pay(self):\n        return helper()\n\n\ndef helper():\n    return 1\n")
    (root / "backend" / "requirements.txt").write_text("flask==3.0.0\nrequests==2.31.0\n")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY backend /app\nEXPOSE 8080\nCMD [\"python\", \"/app/app.py\"]\n")
    (root / "k8s" / "deployment.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: checkout-api\n  namespace: shop\n"
        "  labels:\n    app: checkout-api\nspec:\n  replicas: 2\n  selector:\n    matchLabels:\n      app: checkout-api\n"
        "  template:\n    metadata:\n      labels:\n        app: checkout-api\n    spec:\n      containers:\n"
        "        - name: checkout-api\n          image: registry.example.com/checkout-api:1.0\n")
    (root / "CODEOWNERS").write_text("* @team-payments\n")
    return root


def steps_for(app_id):
    return [
        StubStep(tool="graph_upsert_node", args={
            "id": "party:team-payments", "type": "party", "name": "team-payments", "props": {"kind": "team"},
            "confidence": 0.7, "path": "read/CODEOWNERS"}),
        StubStep(tool="graph_upsert_edge", args={
            "type": "owned_by", "src": app_id, "dst": "party:team-payments", "confidence": 0.7,
            "path": "read/CODEOWNERS"}),
        StubStep(tool="graph_upsert_node", args={
            "id": "connector:logs_search-opensearch", "type": "connector", "name": "opensearch",
            "props": {"category": "logs_search", "subtype": "opensearch", "endpoint_ref": "OPENSEARCH_URL"},
            "confidence": 0.6, "path": "infer"}),
        StubStep(tool="graph_upsert_edge", args={
            "type": "logs_in", "src": app_id, "dst": "connector:logs_search-opensearch", "confidence": 0.6,
            "props": {"index_pattern": "checkout-*"}, "path": "scan/tree-sitter"}),
        StubStep(tool="graph_upsert_edge", args={  # no path: rejected by the tool
            "type": "alerts_to", "src": app_id, "dst": "connector:logs_search-opensearch", "confidence": 0.6}),
        StubStep(tool="graph_upsert_node", args={
            "id": "connector:communication-slack", "type": "connector", "name": "slack",
            "props": {"category": "communication", "subtype": "slack", "endpoint_ref": "SLACK_TOKEN_REF"},
            "confidence": 0.5, "path": "infer"}),
        StubStep(tool="call_connector", args={
            "app_id": app_id, "connector_id": "connector:communication-slack", "method": "read", "args": {}}),
    ]


@pytest.fixture
def env(svc, db_url):
    gate = PrivacyGate()
    runtime = StubRuntime(onboarding_registry(svc, model_id="stub", gate=gate), steps_for("application:checkout"))
    store = AgentStore(db_url)
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[router.get_graph_service] = lambda: svc
    app.dependency_overrides[agents_router.get_agent_store] = lambda: store
    app.dependency_overrides[agents_router.get_harness_runtime] = lambda: runtime
    app.dependency_overrides[router.get_privacy_gate] = lambda: gate
    with TestClient(app) as client:  # one event loop for the whole test: the run is a background asyncio task
        yield client, runtime, gate


def onboard(client, repo, name="checkout"):
    r = client.post("/api/onboard", json={"name": name, "path": str(repo)})
    assert r.status_code == 202, r.text
    for _ in range(300):  # the run is a background task (T99): wait for a terminal status
        j = client.get(f"/api/jobs/{r.json()['job_id']}")
        assert j.status_code == 200
        if j.json()["status"] in ("completed", "partial", "failed"):
            break
        time.sleep(0.1)
    return j.json()


def test_end_to_end_onboarding_on_empty_database(env, svc, repo):
    client, runtime, gate = env
    job = onboard(client, repo)
    steps = {s["name"]: s for s in job["steps"]}
    assert job["status"] == "completed", job
    assert [s["status"] for s in job["steps"]] == ["succeeded"] * 3

    # seed: user-named application, locked, contains edge from the repository
    app = svc.get_node("application:checkout")
    assert (app.source, app.confidence, app.locked) == ("user:local", 1.0, True)
    assert svc.get_node("repository:checkout").type == NodeType.REPOSITORY
    assert svc.get_edge("contains:repository:checkout>application:checkout") is not None

    # layer 1: scanners ran, adapters excluded, facts attached to the user-named application
    l1 = steps["layer1_scan"]["counts"]
    assert l1["first_scan"] and l1["nodes"] > 0 and l1["code_facts"] > 0
    assert "crg" not in l1["scanners"] and len(l1["scanners"]) >= 3
    scanner_nodes = [n for n in svc.list_nodes(limit=1000) if n.source.startswith("scanner:")]
    assert any(n.type == NodeType.DEPLOYMENT for n in scanner_nodes)
    assert {n.id for n in svc.list_nodes(type=NodeType.APPLICATION)} == {"application:checkout"}
    assert svc.get_edge("deployed_as:application:checkout>deployment:checkout-api") is not None or any(
        e.type == EdgeType.DEPLOYED_AS and e.src == "application:checkout" for e in svc.list_edges())

    # layer 2: model facts carry the path in their source; the pathless write was refused
    l2 = steps["layer2_infer"]["counts"]
    assert l2["agent_status"] == "succeeded" and l2["model_edges"] == 2
    own = svc.get_edge("owned_by:application:checkout>party:team-payments")
    assert own.source == "model:stub:read/CODEOWNERS"
    logs = svc.get_edge("logs_in:application:checkout>connector:logs_search-opensearch")
    assert logs.source == "model:stub:scan/tree-sitter" and logs.props == {"index_pattern": "checkout-*"}
    assert svc.get_edge("alerts_to:application:checkout>connector:logs_search-opensearch") is None
    assert "path" in runtime.calls[4]["error"]
    assert runtime.calls[-1]["denied"] is True

    # layer 3: questions generated, the denied private source surfaces as an opt-in question
    l3 = steps["layer3_questions"]["counts"]
    assert l3["privacy_questions"] == 1 and l3["questions"] >= 1
    with psycopg.connect(svc.store.database_url) as c:
        row = c.execute("SELECT status, group_key FROM questions WHERE id = 'grant:slack'").fetchone()
    assert row == ("open", "application:checkout/privacy")


def test_reonboarding_is_incremental(env, svc, repo):
    client, runtime, _ = env
    first = onboard(client, repo)
    second = onboard(client, repo)
    c2 = {s["name"]: s for s in second["steps"]}["layer1_scan"]["counts"]
    assert c2["unchanged"] is True and c2["nodes"] == 0
    (repo / "backend" / "app.py").write_text(
        "import flask\n\nclass Checkout:\n    def refund(self):\n        return 2\n")
    third = onboard(client, repo)
    c3 = {s["name"]: s for s in third["steps"]}["layer1_scan"]["counts"]
    assert c3["first_scan"] is False and c3["changed"] == 1 and c3["code_facts"] > 0
    assert first["status"] == second["status"] == third["status"] == "completed"


def test_failed_scanner_does_not_commit_cache(env, svc, repo, db_url):
    from constellation.scanners.base import Scanner
    from constellation.scanners.registry import ScannerRegistry

    class Boom(Scanner):
        name = "boom"

        def supports(self, ctx):
            return True

        def scan(self, ctx, changed_files=None):
            raise RuntimeError("bad parse")

    client, _, _ = env
    client.app.dependency_overrides[router.get_scanner_registry] = lambda: ScannerRegistry([Boom()])
    job = onboard(client, repo)
    assert job["status"] == "failed" and "boom" in job["error"]
    assert [s["status"] for s in job["steps"]] == ["failed", "succeeded", "succeeded"]  # later layers still run
    with psycopg.connect(db_url) as c:
        assert c.execute("SELECT count(*) FROM scan_state").fetchone()[0] == 0


def test_api_validation_and_unconfigured_runtime(svc, repo, db_url):
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[router.get_graph_service] = lambda: svc
    app.dependency_overrides[agents_router.get_agent_store] = lambda: AgentStore(db_url)
    client = TestClient(app)
    assert client.post("/api/onboard", json={"name": "x", "path": str(repo)}).status_code == 503
    app.dependency_overrides[agents_router.get_harness_runtime] = lambda: StubRuntime(onboarding_registry(svc))
    assert client.post("/api/onboard", json={"name": "x"}).status_code == 422
    assert client.post("/api/onboard", json={"name": "x", "path": "/nope/nowhere"}).status_code == 422
    assert client.post("/api/onboard", json={"name": "x", "repo_url": "--upload-pack=evil"}).status_code == 422
    assert client.post("/api/onboard", json={"name": "x", "path": str(repo), "repo_url": "https://h/x"}).status_code == 422
    assert client.get("/api/jobs/missing").status_code == 404


def test_purpose_goes_on_a_document_node_not_the_locked_application(env, svc, repo):
    from pathlib import Path

    from constellation.harness.onboarding.orchestrator import SKILL_PATH

    skill = Path(SKILL_PATH).read_text()
    assert "`purpose` in the Application node props" not in skill
    assert "documented_in" in skill and "document:<app-slug>-purpose" in skill

    client, _, _ = env
    onboard(client, repo)
    reg = onboarding_registry(svc, model_id="stub")
    # the pitfall: a model write onto the locked Application is ignored
    reg.call("graph_upsert_node", {"id": "application:checkout", "type": "application", "name": "checkout",
                                   "props": {"purpose": "x"}, "confidence": 0.6, "path": "infer"})
    assert "purpose" not in svc.get_node("application:checkout").props
    # the documented route works
    reg.call("graph_upsert_node", {"id": "document:checkout-purpose", "type": "document", "name": "purpose",
                                   "props": {"kind": "summary", "purpose": "Takes payments."},
                                   "confidence": 0.6, "path": "infer"})
    reg.call("graph_upsert_edge", {"type": "documented_in", "src": "application:checkout",
                                   "dst": "document:checkout-purpose", "confidence": 0.6, "path": "infer"})
    assert svc.get_node("document:checkout-purpose").props["purpose"] == "Takes payments."
    assert svc.get_edge("documented_in:application:checkout>document:checkout-purpose") is not None
