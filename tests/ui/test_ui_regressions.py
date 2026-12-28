"""UI regression tests: one per fixed defect from the UI review (defect ids in the test names)."""

import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.ui.apps import dependencies as app_dependencies
from constellation.ui.apps import pages as app_pages
from constellation.graph.model import dependencies as graph_dependencies
from constellation.workflows.sessions import dependencies as session_dependencies
from constellation.workflows.sessions.models import Job, SessionEvent, Step

from tests.ui.test_apps import FakeService, N as AppN

UI = Path(__file__).resolve().parents[2] / "constellation" / "ui" / "web"
T0 = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


def _client_with(**over):
    app = create_app()
    for dep, val in over.items():
        app.dependency_overrides[dep] = val
    return TestClient(app)


def test_d01_missing_app_is_styled_error_page_with_nav():
    app = create_app()
    app.dependency_overrides[graph_dependencies.get_graph_service] = lambda: FakeService([], [])
    app.dependency_overrides[app_dependencies.get_app_jobs] = lambda: None
    r = TestClient(app).get("/apps/application:nope")
    assert r.status_code == 404 and "Application not found" in r.text and "state-error" in r.text
    assert 'href="/apps"' in r.text and "topnav" in r.text and not r.text.lstrip().startswith("{")


def test_d60_jobs_in_top_nav():
    app = create_app()
    app.dependency_overrides[graph_dependencies.get_graph_service] = lambda: FakeService([], [])
    html = TestClient(app).get("/apps").text
    assert 'href="/jobs"' in html and ">Jobs<" in html
    jobs_html = _jobs_client(FakeJobs()).get("/jobs").text
    assert re.search(r'<a href="/jobs" class="active">Jobs</a>', jobs_html)


def test_d61_jobs_in_pages_json():
    import json
    pages = json.loads((Path(__file__).resolve().parents[2] / "dev/ui/pages.json").read_text())
    assert {"name": "jobs", "path": "/jobs"} in pages


class FakeEvents:
    def __init__(self, events):
        self.events = events

    def list_after(self, job_id, after=0, limit=None):
        return self.events


class FakeJobs:
    def __init__(self, jobs=(), events=()):
        self.jobs = {j.id: j for j in jobs}
        self.events = FakeEvents(list(events))

    def list(self, application_id=None, limit=50):
        return list(self.jobs.values())

    def get(self, jid):
        return self.jobs.get(jid)


def _jobs_client(jobs):
    app = create_app()
    app.dependency_overrides[session_dependencies.get_page_jobs] = lambda: jobs
    app.dependency_overrides[session_dependencies.get_transcript_reader] = lambda: None
    return TestClient(app)


def _job(status, layers):
    steps = [Step(name=n, status=s) for n, s in zip(("layer1_scan", "layer2_infer", "layer3_questions"), layers)]
    return Job(id="j1", status=status, subject_id="application:x", steps=steps, created_at=T0, updated_at=T0)


def test_d50_layers_table_follows_events_and_shows_counts():
    events = [SessionEvent(seq=1, type="layer", payload={"name": "layer1_scan", "status": "succeeded",
                                                          "counts": {"nodes": 12, "edges": 14}}, created_at=T0),
              SessionEvent(seq=2, type="layer", payload={"name": "layer3_questions", "status": "succeeded",
                                                          "counts": {"questions": 2}}, created_at=T0)]
    j = _job("completed", ("pending", "pending", "pending"))
    h = _jobs_client(FakeJobs([j], events)).get("/jobs/j1").text
    layers = h.split("<h2 class=\"section-title\">Layers</h2>")[1].split("Timeline")[0]
    assert layers.count(">succeeded<") == 2 and "nodes=12, edges=14" in layers and "questions=2" in layers
    assert ">not run<" in layers  # layer 2 never reported on a finished job


def test_d52_running_layer_on_interrupted_job_is_not_shown_live():
    h = _jobs_client(FakeJobs([_job("interrupted", ("succeeded", "running", "pending"))])).get("/jobs/j1").text
    layers = h.split("<h2 class=\"section-title\">Layers</h2>")[1].split("Timeline")[0]
    assert ">running<" not in layers and ">interrupted<" in layers


def test_d53_failed_fragment_swaps_error_state_instead_of_spinner():
    js = (UI / "static/js/app.js").read_text()
    assert "htmx:responseError" in js and "htmx:sendError" in js and "tpl-state-error" in js and "data-retry" in js
    base = _jobs_client(FakeJobs()).get("/jobs").text
    assert 'id="tpl-state-error"' in base and "state-error" in base and "/static/js/app.js" in base


def test_d36_board_move_failure_returns_error_state():
    from constellation.board import dependencies as board_dependencies
    from tests.ui.test_board import FakeBoard, NODES

    class Broken(FakeBoard):
        def board(self, *, app=None):
            raise RuntimeError("db down")

    app = create_app()
    app.dependency_overrides[board_dependencies.get_board] = lambda: Broken([n.model_copy(deep=True) for n in NODES])
    r = TestClient(app).post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    assert r.status_code == 503 and "state-error" in r.text and "Could not reload the board" in r.text


def test_d33_d31_board_labels_are_words_not_status_keys():
    from tests.ui.test_board import setup
    html = setup()[0].get("/board").text
    assert ">Approve<" in html and ">Reject<" in html  # not the lowercase target keys
    assert "Mr Raised" not in html and "MR raised" in html and ">UAT<" in html


def test_d34_empty_board_shows_one_message_not_nine_empty_columns():
    from constellation.board import dependencies as board_dependencies
    from tests.ui.test_board import FakeBoard, N
    board = FakeBoard([N("application:pay")])
    app = create_app()
    app.dependency_overrides[board_dependencies.get_board] = lambda: board
    html = TestClient(app).get("/board").text
    assert "No tasks yet" in html and 'class="col panel' not in html


def test_d71_wide_pages_use_main_class_not_has_selector():
    app = create_app()
    from constellation.board import dependencies as board_dependencies
    from tests.ui.test_board import FakeBoard, NODES
    app.dependency_overrides[board_dependencies.get_board] = lambda: FakeBoard([n.model_copy(deep=True) for n in NODES])
    c = TestClient(app)
    for path in ("/board", "/graph", "/chat"):
        assert '<main class="wide">' in c.get(path).text, path
    assert '<main class="">' in c.get("/jobs").text
    css = "".join((UI / "static" / p).read_text() for p in ("css/app.css", "chat/chat.css", "graph/graph.css"))
    assert ":has(" not in css and "main.wide" in css


def test_d70_no_inline_style_attributes_in_templates():
    offenders = {str(p.relative_to(UI)): len(re.findall(r'\sstyle="', p.read_text()))
                 for p in (UI / "templates").rglob("*.html") if re.search(r'\sstyle="', p.read_text())}
    assert not offenders, offenders


def test_d70_shared_classes_exist_in_app_css():
    css = (UI / "static/css/app.css").read_text()
    for cls in (".badge-info", ".badge-ok", ".callout", ".board .col", ".htmx-indicator", ".panel-pad"):
        assert cls in css, cls
