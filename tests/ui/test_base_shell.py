from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.graph.model import dependencies as graph_dependencies



class _EmptyService:
    def get_node(self, i):
        return None

    def list_nodes(self, **kw):
        return []

    def list_edges(self, **kw):
        return []


def client():
    app = create_app()
    app.dependency_overrides[graph_dependencies.get_graph_service] = lambda: _EmptyService()
    return TestClient(app)


UI = Path(__file__).resolve().parents[2] / "constellation" / "ui" / "web"


def test_apps_links_stylesheet_without_tailwind():
    html = client().get("/apps").text
    assert "/static/css/app.css" in html
    assert "tailwind" not in html.lower()


def test_tailwind_script_is_gone():
    assert client().get("/static/js/tailwind.js").status_code == 404
    assert client().get("/static/css/app.css").status_code == 200


def test_nav_has_all_links():
    html = client().get("/apps").text
    for href in ("/chat", "/apps", "/graph", "/vendors", "/board", "/jobs"):
        assert f'href="{href}"' in html


def test_component_macros_render():
    env = Environment(loader=FileSystemLoader(str(UI / "templates")))
    m = env.get_template("_components.html").module
    assert "state-empty" in m.state_empty("Nothing here", "Onboard an app")
    assert "state-loading" in m.state_loading()
    assert "state-error" in m.state_error("Load failed")
    assert "chip-user" in m.source_chip("user:ann")
    assert "chip-model" in m.source_chip("model:x")
    assert "badge low" in m.conf_badge(0.5)
    assert "low" not in m.conf_badge(0.9)
