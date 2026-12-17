"""Workspace flow in a real browser: start a session with a stub runtime that asks one confirm_fact, accept it,
see the answered node in the graph pane. Dev only (Playwright)."""

import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")
pytestmark = pytest.mark.dev_ui

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/ui"))
import shots  # noqa: E402


class StubRuntime:
    """Same persisted order as the real orchestrator: events, a low-confidence node, then ask_user and wait."""

    def __init__(self, graph, jobs, events, broker, questions):
        from constellation.harness.privacy import GraphGrantStore, PrivacyGate

        self.graph, self.jobs, self.events, self.broker, self.questions = graph, jobs, events, broker, questions
        self.gate = PrivacyGate(GraphGrantStore(graph))

    async def run(self, job_id):
        from constellation.graph.models import Node, NodeType
        from constellation.harness.onboarding.ask import AskUser

        app_id = self.jobs.get(job_id).subject_id
        self.jobs.set_status(job_id, "running")
        self.events.append(job_id, "layer", {"name": "layer1_scan", "status": "succeeded", "counts": {"files": 3}})
        self.events.append(job_id, "message", {"role": "agent", "text": "Found a CODEOWNERS file."})
        self.graph.upsert_node(Node(id="party:team-pay", type=NodeType.PARTY, name="team-pay", props={"kind": "team"},
                                    confidence=0.5, source="model:claude:x"), actor="model:claude:x")
        proposed = {"edge": {"type": "owned_by", "src": app_id, "dst": "party:team-pay"}}
        await AskUser(self.broker, self.events, self.jobs, self.questions, self.gate, job_id)(
            {"kind": "confirm_fact", "text": "Is team-pay the owner of this service?", "proposed": proposed,
             "target_id": None})
        # the real recorder turns graph_events into this; the stub writes it directly
        self.events.append(job_id, "graph_change", {"action": "upsert", "target_kind": "edge",
                                                    "target_id": f"owned_by:{app_id}>party:team-pay",
                                                    "source": "user:local", "confidence": 1.0})
        self.events.append(job_id, "layer", {"name": "layer3_questions", "status": "succeeded", "counts": {}})
        self.jobs.set_status(job_id, "completed")

    async def resume(self, job_id):
        self.jobs.set_status(job_id, "completed")


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    import psycopg
    import uvicorn

    name = f"constellation_wsflow_{os.getpid()}"
    url = shots.db_url(shots.ADMIN_URL, name)
    shots.drop_db(name)
    with psycopg.connect(shots.ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    repos = tmp_path_factory.mktemp("repos")
    shutil.copytree(ROOT / "fixtures" / "sample-app", repos / "sample-app")
    old = {k: os.environ.get(k) for k in ("DATABASE_URL", "CONSTELLATION_REPOS_ROOT")}
    os.environ["DATABASE_URL"], os.environ["CONSTELLATION_REPOS_ROOT"] = url, str(repos)
    server = None
    try:
        from constellation.api.app import create_app
        from constellation.api.routers import onboarding as ob

        app = create_app()

        def runner(graph=ob.Depends(ob.get_graph_service), jobs=ob.Depends(ob.get_session_jobs),
                   events=ob.Depends(ob.get_event_log), broker=ob.Depends(ob.get_broker),
                   questions=ob.Depends(ob.get_question_service)):
            return StubRuntime(graph, jobs, events, broker, questions)

        app.dependency_overrides[ob.get_session_runner] = runner
        port = shots.free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started
        yield f"http://127.0.0.1:{port}"
    finally:
        if server:
            server.should_exit = True
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        time.sleep(0.5)
        shots.drop_db(name)


def test_start_answer_and_see_node(base):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport=shots.VIEWPORT)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/onboard", wait_until="load")
        assert page.locator("#st-empty").is_visible()
        page.wait_for_selector("#repo-list option", state="attached")
        page.fill("#f-name", "sample-app")
        page.fill("#f-path", "sample-app")
        page.click("#start-btn")
        page.wait_for_selector(".ws-q button:has-text('Accept')")
        assert "session=" in page.url
        assert page.inner_text("#status-text") == "Waiting for your answer"
        page.screenshot(path=str(Path(os.environ.get("TMPDIR", "/tmp")) / "t104-waiting.png"))
        page.click(".ws-q button:has-text('Accept')")
        page.wait_for_selector(".ws-user")
        assert page.locator(".ws-q").get_attribute("data-done") == "1"
        page.wait_for_function("window.workspacePane && workspacePane.cy.getElementById('party:team-pay').nonempty()",
                               timeout=15000)
        page.wait_for_function("document.getElementById('job-chip').textContent === 'completed'")
        assert not errors, errors
        b.close()
