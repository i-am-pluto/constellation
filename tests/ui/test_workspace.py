"""Workspace page (T104): server-rendered shell, repos listing, asset links, no Tailwind."""

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from constellation.api.routers import pages_workspace

UI = Path(pages_workspace.__file__).resolve().parents[2] / "ui"
TAILWIND = re.compile(r'class="[^"]*\b(flex-col|items-center|justify-between|text-sm|bg-white|p-4|px-3|py-2|mt-4|w-full)\b')


def _client() -> TestClient:
    app = FastAPI()
    app.state.templates = Jinja2Templates(directory=str(UI / "templates"))
    app.include_router(pages_workspace.router)
    app.mount("/static", StaticFiles(directory=str(UI / "static")), name="static")
    return TestClient(app)


def test_renders_without_session():
    r = _client().get("/onboard")
    assert r.status_code == 200
    html = r.text
    assert 'data-session=""' in html
    assert 'id="start-form"' in html and 'list="repo-list"' in html
    for src in ("slack", "chat", "session_history"):
        assert f'value="{src}"' in html
    assert "state state-empty" in html and "state state-loading" in html and "state state-error" in html
    assert "badge" in html and "btn btn-primary" in html and 'class="panel' in html
    assert "No session open" in html


def test_renders_with_session():
    r = _client().get("/onboard", params={"session": "abc123"})
    assert r.status_code == 200
    assert 'data-session="abc123"' in r.text
    assert 'href="#"' in r.text  # job link is filled in by the script


def test_session_param_is_escaped():
    r = _client().get("/onboard", params={"session": '"><script>x</script>'})
    assert "<script>x</script>" not in r.text


def test_no_tailwind_classes():
    assert not TAILWIND.search(_client().get("/onboard").text)


def test_assets_linked_and_served():
    c = _client()
    html = c.get("/onboard").text
    for path in ("/static/workspace/graph_pane.css", "/static/workspace/workspace.css",
                 "/static/graph/vendor/cytoscape.min.js", "/static/workspace/graph_pane.js",
                 "/static/workspace/workspace.js", "/static/css/app.css"):
        assert path in html, path
        assert c.get(path).status_code == 200, path


def test_script_contract():
    js = (UI / "static/workspace/workspace.js").read_text()
    assert len(js.splitlines()) < 300
    for needle in ("EventSource", "/api/sessions/", "/answer", "GraphPane.mount", "pane.focus", "pane.refresh",
                   "500", "Reconnecting", "Waiting for your answer", "path_outside_repos", "encodeURIComponent"):
        assert needle in js or needle in (UI / "templates/workspace/onboard.html").read_text(), needle
    assert "innerHTML" not in js  # all event text goes through textContent


def test_repos_listing(tmp_path, monkeypatch):
    (tmp_path / "beta").mkdir()
    (tmp_path / "alpha").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "file.txt").write_text("x")
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path))
    r = _client().get("/api/repos")
    assert r.status_code == 200
    assert r.json() == {"root": str(tmp_path.resolve()), "repos": ["alpha", "beta"]}


def test_repos_listing_missing_root(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path / "nope"))
    assert _client().get("/api/repos").json()["repos"] == []
