"""A real Constellation server for browser tests: a throwaway database, the app in a thread, a scripted harness.

Dev only: these tests need Playwright and a Chromium build (`playwright install chromium`)."""

from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/ui"))
import shots  # noqa: E402

ENV = ("DATABASE_URL", "CONSTELLATION_DATA_DIR", "CONSTELLATION_PUBLIC_URL", "CONSTELLATION_REPOS_ROOT")


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    """The app on a fresh database, served on a free port. `live.runtime.scripts` scripts the agent's turns."""
    import psycopg
    import uvicorn

    from constellation.api.app import create_app
    from constellation.agent.run import dependencies as agent_dependencies
    from constellation.workflows.tools.scripted import ScriptedRuntime

    name = f"constellation_ui_{os.getpid()}_{uuid.uuid4().hex[:6]}"
    url = shots.db_url(shots.ADMIN_URL, name)
    try:
        with psycopg.connect(shots.ADMIN_URL, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{name}"')
    except psycopg.OperationalError as exc:
        pytest.skip(f"test Postgres not reachable: {exc}")
    old = {key: os.environ.get(key) for key in ENV}
    os.environ.update(DATABASE_URL=url, CONSTELLATION_DATA_DIR=str(tmp_path_factory.mktemp("data")),
                      CONSTELLATION_PUBLIC_URL="http://constellation.test",
                      CONSTELLATION_REPOS_ROOT=str(ROOT / "fixtures"))
    agent_dependencies._default_store = None
    server = None
    try:
        app = create_app()
        runtime = ScriptedRuntime(app.state.run_tokens, app.state.tool_services)
        app.state.harness_runtime = runtime
        port = shots.free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started
        yield SimpleNamespace(url=f"http://127.0.0.1:{port}", app=app, runtime=runtime, db_url=url,
                              graph=app.state.graph_service)
    finally:
        if server:
            server.should_exit = True
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        agent_dependencies._default_store = None
        time.sleep(0.5)
        shots.drop_db(name)


@pytest.fixture
def ui_page():
    """A Chromium page that records uncaught page errors in `page.errors`."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport=shots.VIEWPORT)
        page.errors = []
        page.on("pageerror", lambda exc: page.errors.append(str(exc)))
        yield page
        browser.close()
