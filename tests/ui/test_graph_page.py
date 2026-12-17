from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from constellation.api.routers import pages_graph

UI = Path(pages_graph.__file__).resolve().parents[2] / "ui"


def _client() -> TestClient:
    app = FastAPI()
    app.state.templates = Jinja2Templates(directory=str(UI / "templates"))
    app.include_router(pages_graph.router)
    app.mount("/static", StaticFiles(directory=str(UI / "static")), name="static")
    return TestClient(app)


def test_page_renders_and_references_assets():
    r = _client().get("/graph", params={"root": "application:demo", "depth": 2})
    assert r.status_code == 200
    assert "/static/graph/graph.js" in r.text and "/static/graph/vendor/cytoscape.min.js" in r.text
    assert 'value="application:demo"' in r.text


def test_static_assets_served():
    c = _client()
    for path, needle in [("/static/graph/vendor/cytoscape.min.js", "Cytoscape"),
                         ("/static/graph/graph.js", "/api/graph"),
                         ("/static/graph/graph.css", "#cy")]:
        r = c.get(path)
        assert r.status_code == 200 and needle in r.text, path


def test_js_is_thin_and_encodes_ids():
    js = (UI / "static/graph/graph.js").read_text()
    assert len(js.splitlines()) < 300
    assert "encodeURIComponent" in js


def test_focus_param_and_gap_toggle_rendered():
    r = _client().get("/graph", params={"root": "application:demo", "focus": "connector:x"})
    assert 'data-focus="connector:x"' in r.text
    assert 'id="gaps-toggle"' in r.text and "Show gaps" in r.text and "Gaps (0)" in r.text


def test_three_states_present():
    html = _client().get("/graph").text
    assert "state-loading" in html and "state-error" in html and "state-empty" in html
    assert "Nothing here yet. Onboard an application." in html and 'href="/onboard"' in html


def test_no_tailwind_utility_classes():
    html = _client().get("/graph").text
    for cls in ("text-slate", "rounded-xl", "shadow-sm", "flex-wrap", "space-y-", "mb-3", "w-56"):
        assert cls not in html, cls
    assert "text-slate" not in (UI / "static/graph/graph.js").read_text()


def test_js_uses_questions_api_and_focus():
    js = (UI / "static/graph/graph.js").read_text()
    assert "/api/questions?group=" in js and "/answer" in js and "dataset.focus" in js
