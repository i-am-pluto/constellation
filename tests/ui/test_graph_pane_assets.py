from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from constellation.api import app as app_module

UI = Path(app_module.__file__).resolve().parents[1] / "ui"


def _client() -> TestClient:
    app = FastAPI()
    app.mount("/static", StaticFiles(directory=str(UI / "static")), name="static")
    return TestClient(app)


def test_graph_pane_assets_served():
    c = _client()
    js = c.get("/static/workspace/graph_pane.js")
    assert js.status_code == 200 and "GraphPane" in js.text
    css = c.get("/static/workspace/graph_pane.css")
    assert css.status_code == 200 and ".gp" in css.text


def test_graph_pane_exports_contract_methods():
    js = (UI / "static/workspace/graph_pane.js").read_text()
    assert "window.GraphPane = {mount}" in js
    for name in ("refresh", "focus", "onSelect", "highlightLow"):
        assert name in js, name
    assert "/api/graph?root=" in js
    assert "graph/graph.js" not in js
