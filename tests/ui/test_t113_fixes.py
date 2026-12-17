"""T113 regression tests: one per fixed defect from docs/ui-review/REVIEW.md (IDs in the test names)."""

import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import graph as graph_router
from constellation.api.routers import pages_apps, pages_jobs, pages_questions as pq
from constellation.api.routers import questions as qrouter
from constellation.harness.onboarding.jobs import Job, Step
from constellation.sessions.models import SessionEvent

from tests.ui.test_apps import FakeService, N as AppN
from tests.ui.test_questions_page import FakeQuestions, Q, setup as q_setup

UI = Path(pq.__file__).resolve().parents[2] / "ui"
T0 = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


def _client_with(**over):
    app = create_app()
    for dep, val in over.items():
        app.dependency_overrides[dep] = val
    return TestClient(app)


def test_d01_missing_app_is_styled_error_page_with_nav():
    app = create_app()
    app.dependency_overrides[graph_router.get_graph_service] = lambda: FakeService([], [])
    app.dependency_overrides[pages_apps.get_app_jobs] = lambda: None
    r = TestClient(app).get("/apps/application:nope")
    assert r.status_code == 404 and "Application not found" in r.text and "state-error" in r.text
    assert 'href="/apps"' in r.text and "topnav" in r.text and not r.text.lstrip().startswith("{")


def test_d60_jobs_in_top_nav():
    app = create_app()
    app.dependency_overrides[graph_router.get_graph_service] = lambda: FakeService([], [])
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
    app.dependency_overrides[pages_jobs.get_page_jobs] = lambda: jobs
    app.dependency_overrides[pages_jobs.get_transcript_reader] = lambda: None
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


def test_d36_questions_load_failure_is_error_not_empty():
    class Broken(FakeQuestions):
        def list_questions(self, **kw):
            raise RuntimeError("db down")

    app = create_app()
    app.dependency_overrides[qrouter.get_question_service] = lambda: Broken([])
    app.dependency_overrides[qrouter.get_graph_service] = lambda: None
    c = TestClient(app)
    r = c.get("/questions")
    assert r.status_code == 503 and "Could not load the questions" in r.text and "state-error" in r.text
    assert "No open questions" not in r.text
    r = c.get("/questions?type=gaps", headers={"HX-Request": "true"})
    assert r.status_code == 503 and "<html" not in r.text and "state-error" in r.text and "No questions match" not in r.text


def test_d36_board_move_failure_returns_error_state():
    from constellation.api.routers import tasks as tasks_router
    from tests.ui.test_board import FakeBoard, NODES

    class Broken(FakeBoard):
        def board(self, *, app=None):
            raise RuntimeError("db down")

    app = create_app()
    app.dependency_overrides[tasks_router.get_board] = lambda: Broken([n.model_copy(deep=True) for n in NODES])
    r = TestClient(app).post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    assert r.status_code == 503 and "state-error" in r.text and "Could not reload the board" in r.text


def test_d35_gap_has_no_confidence_badge_but_confirmation_does():
    c, _ = q_setup()
    html = c.get("/questions").text
    gap = html.split('value="gap:a:logs_in"')[1].split("</form>")[0]
    assert "0.50" not in gap and "low</span>" not in gap
    conf = html.split('value="confirm:edge"')[1].split("</form>")[0]
    assert "0.50 low" in conf  # confirmations keep the low-confidence badge


def test_d33_d31_board_labels_are_words_not_status_keys():
    from tests.ui.test_board import setup
    html = setup()[0].get("/board").text
    assert ">Approve<" in html and ">Reject<" in html  # not the lowercase target keys
    assert "Mr Raised" not in html and "MR raised" in html and ">UAT<" in html


def test_d34_empty_board_shows_one_message_not_nine_empty_columns():
    from constellation.api.routers import tasks as tasks_router
    from tests.ui.test_board import FakeBoard, N
    board = FakeBoard([N("application:pay")])
    app = create_app()
    app.dependency_overrides[tasks_router.get_board] = lambda: board
    html = TestClient(app).get("/board").text
    assert "No tasks yet" in html and 'class="col panel' not in html


def test_d71_wide_pages_use_main_class_not_has_selector():
    app = create_app()
    from constellation.api.routers import tasks as tasks_router
    from tests.ui.test_board import FakeBoard, NODES
    app.dependency_overrides[tasks_router.get_board] = lambda: FakeBoard([n.model_copy(deep=True) for n in NODES])
    c = TestClient(app)
    for path in ("/board", "/graph", "/onboard"):
        assert '<main class="wide">' in c.get(path).text, path
    assert '<main class="">' in c.get("/connectors").text
    css = "".join((UI / "static" / p).read_text() for p in ("css/app.css", "workspace/workspace.css", "graph/graph.css"))
    assert ":has(" not in css and "main.wide" in css


def test_d70_no_inline_style_attributes_in_templates():
    offenders = {str(p.relative_to(UI)): len(re.findall(r'\sstyle="', p.read_text()))
                 for p in (UI / "templates").rglob("*.html") if re.search(r'\sstyle="', p.read_text())}
    assert not offenders, offenders


def test_d70_shared_classes_exist_in_app_css():
    css = (UI / "static/css/app.css").read_text()
    for cls in (".badge-info", ".badge-ok", ".callout", ".board .col", ".htmx-indicator", ".panel-pad"):
        assert cls in css, cls


def test_d25_node_questions_use_exact_subject_and_label_children():
    js = (UI / "static/graph/graph.js").read_text()
    assert "q.subject_id === id" in js and "to items linked to this one" in js


def test_d15_interrupted_session_disables_answers_and_offers_resume():
    js = (UI / "static/workspace/workspace.js").read_text()
    assert 'card.hold' in js and "interrupted" in js and "Press Resume" in js
    html = TestClient(create_app()).get("/onboard").text
    assert 'id="resume-btn"' in html and "btn-primary" in html.split('id="resume-btn"')[1][:60]


def test_d17b_onboard_has_repo_list_loading_and_error_state():
    js = (UI / "static/workspace/workspace.js").read_text()
    assert "Could not load the folder list" in js and "repo-status" in js
    assert 'id="repo-status"' in TestClient(create_app()).get("/onboard").text


def test_d25_graph_error_text_is_readable_and_edge_types_have_fallback():
    js = (UI / "static/graph/graph.js").read_text()
    assert "Edge types unavailable" in js and "HTTP " in js
