import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.workflows.loops.models import LoopSpec
from constellation.workflows.loops.store import LoopStore


DB_URL = os.environ.get("SESSIONS_API_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test")


@pytest.fixture
def db_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    return DB_URL


@pytest.fixture
def app_loop(db_env):
    app = create_app()
    with psycopg.connect(db_env, autocommit=True) as c:
        c.execute("TRUNCATE loops CASCADE")
    loops = LoopStore(db_env)
    loop = loops.create(LoopSpec(name="<b>Error watch</b>", instruction="Report errors.",
                                 schedule={"every": "day", "at": "08:00"}, application_ids=["application:notes"]), None)
    loops.add_report(loop.id, application_id="application:notes", run_id=None, status="ok", markdown="## Errors\nnone")
    return app, loops, loop


def test_pages_list_loops_and_reports(app_loop):
    app, loops, loop = app_loop
    with TestClient(app) as client:
        listing = client.get("/loops").text
        assert "&lt;b&gt;Error watch" in listing and "daily at 08:00" in listing and 'href="/loops"' in listing
        detail = client.get(f"/loops/{loop.id}").text
        assert "## Errors" in detail and "/static/loops/loops.js" in detail
        assert client.get("/loops/loop-nope").status_code == 404
        report = loops.reports(loop.id)[0]
        md = client.get(f"/api/loops/reports/{report.id}.md")
        assert md.text == "## Errors\nnone" and "attachment" in md.headers["content-disposition"]


def test_pause_resume_run_now_and_delete(app_loop):
    app, loops, loop = app_loop
    with TestClient(app) as client:
        assert client.patch(f"/api/loops/{loop.id}", json={"enabled": False}).json()["enabled"] is False
        assert client.get("/api/loops").json()[0]["enabled"] is False
        loops.claim(loop.id)
        assert client.post(f"/api/loops/{loop.id}/run", json={}).status_code == 409  # already running
        assert client.delete(f"/api/loops/{loop.id}").status_code == 204 and loops.list() == []
        assert client.post(f"/api/loops/{loop.id}/run", json={}).status_code == 404
