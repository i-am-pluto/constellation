"""The live journey: a real Claude run in claude-code mode, from chat. Scan fixtures/sample-app, then ask who owns
it; the reply must stream and name the owner CODEOWNERS gives (team-sample).

Skipped unless CONSTELLATION_LIVE=1 (it uses the host's `claude` login and costs a model run)."""

from __future__ import annotations

import os
import socket
import threading
import time

import httpx
import pytest

from tests.e2e.conftest import FIXTURE

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(os.environ.get("CONSTELLATION_LIVE") != "1", reason="set CONSTELLATION_LIVE=1")]
TURN_TIMEOUT = 600


@pytest.fixture
def server(empty_db, monkeypatch):
    import uvicorn

    from constellation.api.app import create_app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    for key, value in {"DATABASE_URL": empty_db, "CONSTELLATION_REPOS_ROOT": str(FIXTURE.parent),
                       "CONSTELLATION_HARNESS": "claude-code", "CONSTELLATION_PUBLIC_URL": url,
                       "CONSTELLATION_INTERNAL_URL": url}.items():
        monkeypatch.setenv(key, value)
    app = create_app()
    assert app.state.harness_runtime.readiness().ok, app.state.harness_runtime.readiness().message
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    yield app, httpx.Client(base_url=url, timeout=30)
    srv.should_exit = True


def events(app, chat_id):
    return [(e.type.value, e.payload) for e in app.state.event_log.list_after(chat_id)]


def say(app, client, chat_id, text):
    turn = client.post(f"/api/chat/{chat_id}/messages", json={"text": text}).json()["turn"]
    deadline = time.monotonic() + TURN_TIMEOUT
    while time.monotonic() < deadline:
        log = events(app, chat_id)
        if ("turn", {"state": "end", "n": turn}) in log:
            start = log.index(("turn", {"state": "start", "n": turn}))
            return log[start:]
        time.sleep(2)
    raise AssertionError(f"turn {turn} did not end in {TURN_TIMEOUT}s")


def test_scan_then_ask_who_owns_it(server):
    app, client = server
    chat_id = client.post("/api/chat", json={}).json()["id"]

    first = say(app, client, chat_id, f"Scan {FIXTURE} as sample-app.")
    assert any(kind == "tool" and payload["name"] == "start_scan" for kind, payload in first), first
    deadline = time.monotonic() + TURN_TIMEOUT
    while time.monotonic() < deadline:
        jobs = client.get("/api/sessions", params={"application_id": "application:sample-app"}).json()
        if jobs and jobs[0]["status"] in ("completed", "partial", "failed"):
            break
        time.sleep(3)
    assert jobs and jobs[0]["status"] == "completed", jobs

    second = say(app, client, chat_id, "Who owns sample-app?")
    assert any(kind == "message_delta" for kind, _ in second), "the reply did not stream"
    replies = [payload.get("text", "") for kind, payload in second if kind == "message"]
    proposals = [payload for kind, payload in second if kind == "proposal"]
    assert any("team-sample" in text for text in replies) or any("team-sample" in str(p) for p in proposals), replies
