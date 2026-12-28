"""Vendor login: OAuth (discovery, registration, PKCE, refresh) and static tokens, stored encrypted."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import parse_qs, urlparse

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.integrations.vendors import oauth_routes
from constellation.integrations.vendors import dependencies as vendor_dependencies
from constellation.integrations.vendors import routes as vendor_routes
from constellation.integrations.vendors import client as vendor_client
from constellation.integrations.vendors.store import VendorStore
from tests.vendors.fake_oauth_server import FakeOAuthServer

PUBLIC = "http://127.0.0.1:7811"


@pytest.fixture
def fake():
    server = FakeOAuthServer().start()
    yield server
    server.stop()


@pytest.fixture
def app_client(clean_vendors, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("CONSTELLATION_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", clean_vendors)
    with psycopg.connect(clean_vendors, autocommit=True) as c:
        c.execute("TRUNCATE vendor_tokens")
    app = FastAPI()
    app.include_router(vendor_routes.router)
    app.include_router(oauth_routes.router)
    app.dependency_overrides[vendor_dependencies.get_vendor_store] = lambda: VendorStore(clean_vendors)
    with TestClient(app) as client:
        yield client


def add_remote(client, fake) -> dict:
    created = client.post("/api/vendors", json={"source": f"{fake.base}/mcp", "kind": "mcp", "name": "remote"})
    assert created.status_code == 201, created.text
    return created.json()


def login(client, fake) -> None:
    started = client.post("/api/vendors/remote/login", json={})
    assert started.status_code == 200, started.text
    url = urlparse(started.json()["authorize_url"])
    params = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.path == "/authorize" and params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256" and params["client_id"] == "client-1"
    assert params["redirect_uri"] == f"{PUBLIC}/oauth/callback" and params["resource"] == f"{fake.base}/mcp"
    fake.challenge = params["code_challenge"]
    done = client.get("/oauth/callback", params={"code": "good-code", "state": params["state"]})
    assert done.status_code == 200 and "Connected" in done.text, done.text


def test_oauth_flow_pkce_and_resource_metadata(app_client, fake, clean_vendors):
    assert add_remote(app_client, fake)["status"] == "needs_login"
    login(app_client, fake)
    vendor = app_client.get("/api/vendors/remote").json()
    assert vendor["status"] == "ready" and vendor["auth"] == "oauth"
    assert {t["name"]: t["access"] for t in vendor["tools"]} == {"lookup": "read", "post": "write"}
    assert fake.registered[0]["redirect_uris"] == [f"{PUBLIC}/oauth/callback"]
    with psycopg.connect(clean_vendors) as c:
        stored = b"".join(bytes(r[0]) for r in c.execute("SELECT ciphertext FROM vendor_tokens"))
    assert stored and b"access-token" not in stored and b"refresh-" not in stored


def test_callback_with_unknown_state_is_refused(app_client):
    response = app_client.get("/oauth/callback", params={"code": "x", "state": "nope"})
    assert response.status_code == 400


def test_401_marks_needs_login_and_hides_token(app_client, fake, caplog):
    add_remote(app_client, fake)
    login(app_client, fake)
    caplog.set_level(logging.DEBUG)
    ok = asyncio.run(vendor_client.call_tool("remote", "remote", "lookup", {"text": "pay"}))
    assert ok.ok and "looked up pay" in ok.content
    fake.valid_tokens.clear()  # the vendor revokes the token
    outcome = asyncio.run(vendor_client.call_tool("remote", "remote", "lookup", {}))
    assert not outcome.ok and outcome.error == "login expired: reconnect the vendor"
    vendor = app_client.get("/api/vendors/remote").json()
    assert vendor["status"] == "needs_login"
    assert "access-token" not in caplog.text and "access-token" not in str(vendor)


def test_expired_token_is_refreshed_for_runs(app_client, fake, clean_vendors):
    add_remote(app_client, fake)
    login(app_client, fake)
    with psycopg.connect(clean_vendors, autocommit=True) as c:
        c.execute("UPDATE vendor_tokens SET expires_at = now() - interval '1 minute'")
    headers = asyncio.run(vendor_client.auth_headers("remote", "remote"))
    assert headers == {"Authorization": "Bearer access-token-2"}
    assert fake.token_requests[-1]["grant_type"] == "refresh_token"


def test_static_token_header(app_client, fake):
    add_remote(app_client, fake)
    saved = app_client.post("/api/vendors/remote/token", json={"server": "remote", "token": "static-xyz"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "ready" and saved.json()["auth"] == "token"
    assert "static-xyz" not in saved.text
    assert asyncio.run(vendor_client.auth_headers("remote", "remote")) == {"Authorization": "Bearer static-xyz"}
    assert app_client.post("/api/vendors/remote/test", json={}).json()["ok"] is True


def test_token_refused_without_secret_key(app_client, fake, monkeypatch):
    add_remote(app_client, fake)
    monkeypatch.delenv("CONSTELLATION_SECRET_KEY")
    refused = app_client.post("/api/vendors/remote/token", json={"server": "remote", "token": "static-xyz"})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "secret_key_missing"


def test_client_metadata_document_for_https_public_url(app_client, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "https://constellation.example.ts.net:8459")
    from constellation.integrations.vendors import oauth

    assert oauth.client_metadata_url() is None  # opt-in: a tailnet URL is not reachable by vendors
    monkeypatch.setenv("CONSTELLATION_OAUTH_CIMD", "1")
    assert oauth.client_metadata_url() == "https://constellation.example.ts.net:8459/oauth/client-metadata.json"
    doc = app_client.get("/oauth/client-metadata.json").json()
    assert doc["client_id"] == "https://constellation.example.ts.net:8459/oauth/client-metadata.json"
    assert doc["redirect_uris"] == ["https://constellation.example.ts.net:8459/oauth/callback"]
