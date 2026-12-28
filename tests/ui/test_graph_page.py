"""Graph page shell: the shared graph view (graph_view.js) with the fcose layout, mounted editable."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from constellation.graph.model import pages as graph_pages

UI = Path(__file__).resolve().parents[2] / "constellation" / "ui" / "web"


def _client() -> TestClient:
    app = FastAPI()
    app.state.templates = Jinja2Templates(directory=str(UI / "templates"))
    app.include_router(graph_pages.router)
    app.mount("/static", StaticFiles(directory=str(UI / "static")), name="static")
    return TestClient(app)


def test_page_renders_and_references_assets():
    r = _client().get("/graph?root=application:demo&depth=2")
    assert r.status_code == 200
    for asset in ("vendor/cytoscape.min.js", "vendor/layout-base.js", "vendor/cose-base.js",
                  "vendor/cytoscape-fcose.js", "graph_view.js"):
        assert f"/static/graph/{asset}" in r.text, asset
    assert 'data-root="application:demo"' in r.text and 'data-depth="2"' in r.text


def test_depth_is_bounded():
    assert _client().get("/graph?depth=99").status_code == 422


def test_static_assets_served_with_pinned_versions():
    c = _client()
    for path, needle in [("/static/graph/vendor/cytoscape.min.js", "Cytoscape"),
                         ("/static/graph/vendor/cytoscape-fcose.js", "cytoscape-fcose@2.2.0"),
                         ("/static/graph/vendor/cose-base.js", "cose-base@2.2.0"),
                         ("/static/graph/vendor/layout-base.js", "layout-base@2.0.1"),
                         ("/static/graph/graph_api.js", "/api/graph"),
                         ("/static/graph/graph.css", ".gv-cy")]:
        r = c.get(path)
        assert r.status_code == 200 and needle in r.text, path


def test_focus_param_rendered():
    assert 'data-focus="connector:x"' in _client().get("/graph?focus=connector:x").text


def test_view_contract():
    js = "".join(p.read_text() for p in sorted((UI / "static/graph").glob("*.js")))
    for needle in ("encodeURIComponent", "/api/search", "/api/types", "/connection-info", "fcose", "window.GraphView"):
        assert needle in js, needle
    assert "innerHTML" not in js  # all text goes in through textContent


def test_no_tailwind_utility_classes():
    html = _client().get("/graph").text
    for cls in ("text-slate", "rounded-xl", "shadow-sm", "space-y-", "mb-3", "w-56"):
        assert cls not in html, cls
