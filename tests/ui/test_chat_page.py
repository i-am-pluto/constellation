"""Chat page (T122): server-rendered shell, nav, redirect, asset links, no Tailwind."""

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from constellation.workflows.chat import pages as chat_pages

UI = Path(__file__).resolve().parents[2] / "constellation" / "ui" / "web"
TAILWIND = re.compile(r'class="[^"]*\b(flex-col|items-center|justify-between|text-sm|bg-white|p-4|px-3|py-2|mt-4|w-full)\b')


def _client() -> TestClient:
    app = FastAPI()
    app.state.templates = Jinja2Templates(directory=str(UI / "templates"))
    app.include_router(chat_pages.router)
    app.mount("/static", StaticFiles(directory=str(UI / "static")), name="static")
    return TestClient(app)


def test_renders_shell():
    r = _client().get("/chat")
    assert r.status_code == 200
    html = r.text
    assert 'data-chat=""' in html
    for needle in ('id="new-chat"', 'id="list"', 'id="feed"', 'id="msg"', 'id="send"', 'id="pane"', 'id="banner"',
                   'id="starters"', 'id="stop"', 'id="toggle-graph"'):
        assert needle in html, needle
    assert "ch-welcome" in html and "state state-loading" in html and "state state-error" in html


def test_chat_param_and_escaping():
    assert 'data-chat="abc123"' in _client().get("/chat", params={"chat": "abc123"}).text
    assert "<script>x</script>" not in _client().get("/chat", params={"chat": '"><script>x</script>'}).text


def test_no_tailwind():
    assert not TAILWIND.search(_client().get("/chat").text)


def test_assets_linked_and_served():
    c = _client()
    html = c.get("/chat").text
    for path in ("/static/chat/chat.css", "/static/chat/chat.js", "/static/graph/graph_view.js",
                 "/static/graph/graph.css", "/static/graph/vendor/cytoscape.min.js",
                 "/static/graph/vendor/cytoscape-fcose.js", "/static/css/app.css"):
        assert path in html, path
        assert c.get(path).status_code == 200, path


def test_script_contract():
    scripts = sorted(p for p in (UI / "static/chat").glob("*.js") if p.name != "markdown.js")
    js = "".join(p.read_text() for p in scripts)
    for needle in ("EventSource", "/api/sessions/", "/proposals/", "/api/chat", "/messages", "GraphView.mount",
                   "pane.focus", "pane.refresh", "user_message", "message_delta", "proposal_decided",
                   "turn_in_progress", "shiftKey", "/stop", "/api/chat/suggestions"):
        assert needle in js, needle
    assert "innerHTML" not in js


def test_nav_has_chat_first_and_root_redirects():
    from constellation.api.app import create_app

    c = TestClient(create_app())
    html = c.get("/chat").text
    nav = re.findall(r'<nav class="main">(.*?)</nav>', html, re.S)[0]
    assert re.findall(r'href="([^"]+)"', nav)[0] == "/chat"
    assert 'class="active"' in nav.split("Graph")[0]
    r = c.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/chat"
    assert c.get("/onboard").status_code == 404 and c.get("/questions").status_code == 404
