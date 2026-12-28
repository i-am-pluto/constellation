"""Done-means checks (T80): startup, onboarding on an empty DB, plugin drop-in, gap fix, repo hygiene."""
import re
import time
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from tests.e2e.conftest import onboarding_script

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "sample-app"
APP_ID = "application:sample-app"


def wait_terminal(client, job_id, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "partial", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} did not finish: {job['status']}")


def onboard(client, name="sample-app", *, ask=False):
    client.app.state.test_runtime.scripts.append(onboarding_script(ask=ask))
    r = client.post("/api/onboard", json={"name": name, "path": str(FIXTURE)})
    assert r.status_code == 202, r.text
    return r.json(), wait_terminal(client, r.json()["job_id"])


# ------------------------------------------------------------------ Done 1 (non-docker part): system serves
def test_startup_serves_health_pages_and_wiring(client, app):
    assert client.get("/api/health").json() == {"status": "ok"}
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/chat"
    for page in ("/chat", "/apps", "/graph", "/vendors", "/board", "/jobs"):
        assert client.get(page).status_code == 200, page
    assert 'class="main"' in client.get("/graph").text  # graph page extends base.html
    types = client.get("/api/edge-types").json()
    assert len(types) == 19 and {"concerns", "stores_data_in"} <= {t["name"] for t in types}
    assert {"src": "task", "dst": "application"} in next(t for t in types if t["name"] == "concerns")["allowed"]
    assert app.state.backstage_repo_root is None
    r = client.post("/api/backstage/write", json={"application_id": APP_ID, "confirm": True})
    assert r.status_code in (400, 403, 404, 409, 422, 503)


def test_default_wiring_is_shared_and_lazy(empty_db, monkeypatch):
    from starlette.requests import Request

    from constellation.api import app as appmod
    from constellation.workflows.chat import dependencies as chat_dependencies
    from constellation.graph.model import dependencies as graph_dependencies
    from constellation.agent.harness import dependencies as harness_dependencies
    from constellation.workflows.questions import dependencies as question_dependencies
    from constellation.workflows.sessions import dependencies as session_dependencies
    from constellation.workflows.tools import dependencies as tool_dependencies

    monkeypatch.setenv("DATABASE_URL", empty_db)
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "http://constellation.test")
    app = appmod.create_app()
    req = Request({"type": "http", "app": app, "headers": []})
    assert graph_dependencies.get_graph_service(req) is app.state.graph_service
    assert session_dependencies.get_event_log(req) is app.state.event_log
    assert session_dependencies.get_session_jobs(req, events=app.state.event_log) is app.state.jobs
    assert chat_dependencies.get_tool_services(req, graph=app.state.graph_service) is app.state.tool_services
    assert tool_dependencies.get_run_tokens(req) is app.state.run_tokens
    assert question_dependencies.get_question_service(req, graph=app.state.graph_service) is app.state.questions
    assert harness_dependencies.get_harness_runtime(req) is app.state.harness_runtime
    assert app.state.graph_service.store.database_url == empty_db


def test_startup_without_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    c = TestClient(create_app())
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/nodes").status_code == 503


# ------------------------------------------------------------------ Done 2: onboarding on an empty DB
def test_onboarding_end_to_end_on_empty_database(client, app):
    ids, job = onboard(client)
    assert job["status"] == "completed", job
    assert [s["name"] for s in job["steps"]] == ["layer1_scan", "layer2_infer", "layer3_questions"]
    assert ids["application_id"] == APP_ID

    g = client.get("/api/graph", params={"min_conf": 0}).json()
    nodes = {n["data"]["id"]: n["data"] for n in g["nodes"]}
    assert APP_ID in nodes
    for d in [*nodes.values(), *(e["data"] for e in g["edges"])]:  # every fact carries confidence and provenance
        assert 0 <= d["confidence"] <= 1 and d["provenance"], d
    assert nodes[APP_ID]["provenance"].startswith("user:") and nodes[APP_ID]["locked"]
    assert any(d["provenance"].startswith("scanner:") for d in nodes.values())
    assert any(d["type"] == "deployment" for d in nodes.values())
    model_edges = [e["data"] for e in g["edges"] if e["data"]["provenance"].startswith("model:")]
    assert {e["type"] for e in model_edges} == {"logs_in"}  # owned_by is already a higher-ranked scanner fact
    owner = next(e["data"] for e in g["edges"] if e["data"]["type"] == "owned_by")
    assert owner["provenance"].startswith("scanner:")
    assert all(e["confidence"] < 0.7 for e in model_edges)

    qs = client.get("/api/questions").json()
    assert qs and {"id", "group", "subject_id", "text", "proposed", "confidence", "status"} <= set(qs[0])
    assert any(q["group"].startswith(APP_ID) for q in qs)


# ------------------------------------------------------------------ Done 4: gap found and fixed, user answer locked
def test_gap_fix_through_questions_api_is_locked_and_survives_rescan(client, app):
    graph = app.state.graph_service
    onboard(client)
    qs = client.get("/api/questions", params={"group": APP_ID}).json()  # call 1: find the gap
    gap = next(q for q in qs if q["id"] == f"gap:{APP_ID}:notifies_via")
    assert gap["proposed"]["dst"] == "connector:comms-slack"  # the single eligible connector is suggested
    eid = f"notifies_via:{APP_ID}>connector:comms-slack"
    assert graph.get_edge(eid) is None
    r = client.post(f"/api/questions/{gap['id']}/answer", json={"action": "accept", "answered_by": "alice"})  # call 2
    assert r.status_code == 200, r.text
    t = r.json()["target"]
    assert t["id"] == eid and t["locked"] and t["confidence"] == 1.0 and t["source"] == "user:alice"

    _, job = onboard(client)  # rescan
    assert job["status"] == "completed", job
    after = graph.get_edge(eid)
    assert after.locked and after.source == "user:alice" and after.confidence == 1.0
    assert gap["id"] not in {q["id"] for q in client.get("/api/questions").json()}
    assert client.post(f"/api/questions/{gap['id']}/answer", json={"action": "accept"}).status_code == 409


def test_confirm_answer_locks_fact_and_survives_rescan(client, app):
    onboard(client)
    q = next(q for q in client.get("/api/questions").json() if q["id"].startswith("confirm:logs_in"))
    r = client.post(f"/api/questions/{q['id']}/answer", json={"action": "edit", "value": {"index_pattern": "mine-*"},
                                                              "answered_by": "alice"})
    assert r.status_code == 200 and r.json()["target"]["locked"]
    onboard(client)
    e = app.state.graph_service.get_edge(q["subject_id"])
    assert e.locked and e.source == "user:alice" and e.props == {"index_pattern": "mine-*"}


def test_reject_tombstones_and_rescan_does_not_resurrect(client, app):
    onboard(client)
    q = next(q for q in client.get("/api/questions").json() if q["id"].startswith("confirm:logs_in"))
    r = client.post(f"/api/questions/{q['id']}/answer", json={"action": "reject"})
    assert r.json()["target"]["tombstoned"] is True
    onboard(client)
    e = app.state.graph_service.store.get_edge(q["subject_id"], include_tombstoned=True)
    assert e.tombstoned and e.locked


# ------------------------------------------------------------------ board edges
def test_board_task_gets_concerns_edges(client, app):
    onboard(client)
    r = client.post("/api/tasks", json={"title": "t", "source": "agent:x", "dedupe_key": "k",
                                        "linked": [APP_ID, "repository:sample-app"]})
    assert r.status_code == 201, r.text
    edges = app.state.graph_service.list_edges(src=r.json()["id"])
    assert {(e.type, e.dst) for e in edges} == {("concerns", APP_ID), ("concerns", "repository:sample-app")}


# ------------------------------------------------------------------ hygiene
CORE = ["constellation/graph/model", "constellation/agent/harness", "constellation/workflows/onboarding", "constellation/api/app.py",
        "constellation/graph/scanners/models.py", "constellation/graph/scanners/ports.py",
        "constellation/graph/scanners/registry.py", "constellation/graph/scanners/importer.py",
        "constellation/integrations/vendors/models.py", "constellation/integrations/vendors/service.py", "constellation/integrations/vendors/bundle.py",
        "constellation/integrations/vendors/inspect.py", "constellation/workflows/tools"]
CORE_ROUTERS = ["graph/model/routes.py", "board/routes.py", "workflows/questions/routes.py", "workflows/onboarding/routes.py",
                "agent/run/routes.py", "graph/scanners/backstage/routes.py"]
VENDORS = re.compile(r"\b(jira|gitlab|slack|opensearch|kubectl|datadog|github|pagerduty|confluence)\b", re.I)
ALLOWED_VENDOR_FILES = {"constellation/workflows/onboarding/orchestrator.py",
                        "constellation/workflows/onboarding/SKILL.md"}


def _py_files(rel):
    p = ROOT / rel
    return [p] if p.is_file() else sorted(p.rglob("*.py"))


def test_no_scheduler_imports():
    pat = re.compile(r"apscheduler|crontab|^import schedule\b", re.I | re.M)  # loops use their own small ticker
    hits = [str(f) for f in (ROOT / "constellation").rglob("*.py") if pat.search(f.read_text())]
    assert hits == []
    toml = (ROOT / "pyproject.toml").read_text().lower()
    assert "apscheduler" not in toml and "celery" not in toml


def test_no_vendor_names_in_core_modules():
    files = [f for rel in CORE for f in _py_files(rel)]
    files += [ROOT / "constellation" / n for n in CORE_ROUTERS]
    bad = {}
    for f in files:
        rel = str(f.relative_to(ROOT))
        found = sorted({m.group(0).lower() for m in VENDORS.finditer(f.read_text())})
        if found:
            bad[rel] = found
    # privacy/orchestrator mention chat sources by design (private-source keys, guidance text), not integrations
    allowed = {k: v for k, v in bad.items() if k in ALLOWED_VENDOR_FILES and set(v) <= {"slack"}}
    assert {k: v for k, v in bad.items() if k not in allowed} == {}, bad


def test_no_secrets_in_repo():
    pat = re.compile(r"(AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[0-9A-Za-z-]{10,}|"
                     r"ghp_[0-9A-Za-z]{30,}|glpat-[0-9A-Za-z_-]{15,}|sk-ant-[0-9A-Za-z_-]{20,})")
    fake_token_fixtures = {"test_framework.py", "test_slack_webhook.py"}  # scrubber tests, obviously fake tokens
    hits = []
    for base in ("constellation", "fixtures", "tests", "Dockerfile", "docker-compose.yml", "pyproject.toml"):
        p = ROOT / base
        for f in ([p] if p.is_file() else p.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix not in {".png", ".js"} \
                    and not f.name.endswith(".min.js") \
                    and f.name not in fake_token_fixtures:
                if pat.search(f.read_text(errors="ignore")):
                    hits.append(str(f))
    assert hits == []


def test_every_data_file_is_packaged():
    """The Docker image does `pip install .`: data files not in package-data would be missing there."""
    import tomllib
    from fnmatch import fnmatch

    globs = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["constellation"]
    pkg = ROOT / "constellation"
    missing = [str(f.relative_to(pkg)) for f in pkg.rglob("*")
               if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"
               and not any(fnmatch(f.relative_to(pkg).as_posix(), g.replace("**/", "*")) for g in globs)]
    assert missing == []
