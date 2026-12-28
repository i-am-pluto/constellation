"""Onboarding and maintaining vendors through /api/vendors."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.integrations.vendors import dependencies as vendor_dependencies
from constellation.integrations.vendors import routes as vendor_routes
from constellation.integrations.vendors.store import VendorStore
from tests.vendors.conftest import echo_stdio, make_plugin


@pytest.fixture
def client(clean_vendors, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_DATA_DIR", str(tmp_path / "data"))
    app = FastAPI()
    app.include_router(vendor_routes.router)
    app.dependency_overrides[vendor_dependencies.get_vendor_store] = lambda: VendorStore(clean_vendors)
    return TestClient(app)


def test_plugin_round_trip(client, tmp_path):
    plugin = make_plugin(tmp_path / "notes-plugin", mcp={"echo": echo_stdio()})
    created = client.post("/api/vendors", json={"source": str(plugin), "kind": "plugin", "categories": ["docs"]})
    assert created.status_code == 201, created.text
    vendor = created.json()
    assert vendor["id"] == "notes" and vendor["status"] == "ready" and vendor["categories"] == ["docs"]
    assert {t["name"]: t["access"] for t in vendor["tools"]} == {"echo": "read", "shout": "write"}
    assert vendor["skills"][0]["name"] == "notes-docs"
    assert vendor["plugin_dir"].startswith(str(tmp_path / "data" / "vendors"))

    assert [v["id"] for v in client.get("/api/vendors").json()] == ["notes"]

    patched = client.patch("/api/vendors/notes", json={"categories": ["docs", "comms"],
                                                       "tool_access": {"echo:shout": "read"}})
    assert patched.status_code == 200, patched.text
    assert client.post("/api/vendors/notes/inspect").status_code == 200
    again = client.get("/api/vendors/notes").json()
    shout = next(t for t in again["tools"] if t["name"] == "shout")
    assert shout["access"] == "read" and shout["access_overridden"]
    assert again["categories"] == ["docs", "comms"] and again["drift"] == []

    assert client.delete("/api/vendors/notes").status_code == 204
    assert client.get("/api/vendors/notes").status_code == 404
    assert not (tmp_path / "data" / "vendors" / "notes").exists()


def test_mcp_vendor_from_url_needs_inspection_to_be_ready(client):
    created = client.post("/api/vendors", json={"source": "https://mcp.unreachable.invalid/mcp", "kind": "mcp",
                                                "name": "Remote Docs"})
    assert created.status_code == 201, created.text
    vendor = created.json()
    assert vendor["id"] == "remote-docs" and vendor["servers"] == {
        "remote-docs": {"type": "http", "url": "https://mcp.unreachable.invalid/mcp"}}
    assert vendor["status"] == "error" and vendor["error"]


def test_disable_and_duplicate_and_bad_source(client, tmp_path):
    plugin = make_plugin(tmp_path / "p")
    assert client.post("/api/vendors", json={"source": str(plugin), "kind": "plugin"}).status_code == 201
    dup = client.post("/api/vendors", json={"source": str(plugin), "kind": "plugin"})
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "vendor_exists"
    assert client.patch("/api/vendors/notes", json={"disabled": True}).json()["status"] == "disabled"
    bad = client.post("/api/vendors", json={"source": str(tmp_path / "missing"), "kind": "plugin"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "bad_bundle"
    assert client.patch("/api/vendors/notes", json={"tool_access": {"x:y": "maybe"}}).status_code == 422


def test_update_refetches_and_reports_drift(client, tmp_path):
    plugin = make_plugin(tmp_path / "p", mcp={"echo": echo_stdio()})
    client.post("/api/vendors", json={"source": str(plugin), "kind": "plugin"})
    make_plugin(plugin, skills={"notes-docs": "changed", "notes-comms": "new"}, mcp={})
    updated = client.post("/api/vendors/notes/update")
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert {s["name"] for s in body["skills"]} == {"notes-docs", "notes-comms"}
    assert set(body["drift"]) == {"removed: echo", "removed: shout"}


def test_catalog_add_local_bundle_and_settings(client, tmp_path):
    catalog = client.get("/api/vendors/catalog").json()
    assert {"markdown-docs", "notion", "slack"} <= {e["id"] for e in catalog}
    created = client.post("/api/vendors", json={"catalog": "markdown-docs"})
    assert created.status_code == 201, created.text
    vendor = created.json()
    assert vendor["categories"] == ["docs"] and vendor["status"] == "ready" and vendor["subtype"] == "markdown-docs"
    assert "markdown_read" in {t["name"] for t in vendor["tools"]}
    docs = tmp_path / "docs-root"
    docs.mkdir()
    (docs / "README.md").write_text("# Hello\n")
    patched = client.patch("/api/vendors/markdown-docs", json={"settings": {"markdown-docs": {"DOCS_ROOT": str(docs)}}})
    assert patched.json()["servers"]["markdown-docs"]["env"] == {"DOCS_ROOT": str(docs)}
    tested = client.post("/api/vendors/markdown-docs/test", json={"tool": "markdown_list"})
    assert tested.json()["ok"] is True and "Hello" in tested.json()["content"]
    bad = client.patch("/api/vendors/markdown-docs", json={"settings": {"markdown-docs": {"bad name": "x"}}})
    assert bad.status_code == 422
    assert client.post("/api/vendors", json={"catalog": "nope"}).status_code == 404
