"""End-to-end fixtures: a truly empty database, the app with a deterministic ScriptedRuntime."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.agent.run import dependencies as agent_dependencies
from constellation.workflows.tools.scripted import ScriptedRuntime

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "sample-app"
DB_URL = os.environ.get("E2E_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55443/constellation_test")
APP_ID = "application:sample-app"
CONN = "connector:logs-opensearch"
EDGE_ID = f"logs_in:{APP_ID}>{CONN}"
QUESTION_TEXT = "Does sample-app log to OpenSearch?"
CRED_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK",
             "CLAUDE_CODE_USE_VERTEX", "AWS_REGION", "AWS_PROFILE")


@pytest.fixture(scope="session")
def db_url():
    try:
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute("SELECT 1")
    except psycopg.OperationalError as e:
        pytest.skip(f"e2e Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def empty_db(db_url):
    """A truly empty database: schema dropped, migrations re-applied by create_app()."""
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
    agent_dependencies._default_store = None
    return db_url


def onboarding_script(app_id=APP_ID, *, ask=True, question_text=QUESTION_TEXT):
    """The layer-2 script: record a low-confidence connector node and edge, optionally ask to confirm the edge."""
    edge = {"type": "logs_in", "src": app_id, "dst": CONN, "props": {"index_pattern": "sample-*"}}
    steps = [
        ("tool", "record_model_fact", {
            "kind": "node", "how": "infer", "confidence": 0.5,
            "spec": {"id": CONN, "type": "connector", "name": "opensearch",
                     "props": {"category": "logs", "subtype": "opensearch",
                               "endpoint_ref": "OPENSEARCH_URL"}}}),
        ("tool", "record_model_fact", {
            "kind": "node", "how": "infer", "confidence": 0.5,
            "spec": {"id": "connector:comms-slack", "type": "connector", "name": "slack",
                     "props": {"category": "comms", "subtype": "slack",
                               "endpoint_ref": "SLACK_TOKEN_REF"}}}),
        ("tool", "record_model_fact", {
            "kind": "edge", "how": "infer", "confidence": 0.5, "spec": edge}),
    ]
    if ask:
        steps.append(("tool", "create_question", {
            "text": question_text, "subject_id": app_id, "proposed": {"edge": edge}}))
    steps.append(("delta", "inferred logging"))
    return steps


def fresh_app(monkeypatch, db_url, *, ready=True, scripts=()):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(FIXTURE.parent))
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "http://constellation.test")
    for var in CRED_VARS:
        monkeypatch.delenv(var, raising=False)
    agent_dependencies._default_store = None
    app = create_app()
    runtime = ScriptedRuntime(app.state.run_tokens, app.state.tool_services,
                              scripts=[list(s) for s in scripts], ready=ready)
    app.state.harness_runtime = runtime
    app.state.test_runtime = runtime
    return app


@pytest.fixture
def app(empty_db, monkeypatch):
    return fresh_app(monkeypatch, empty_db)


@pytest.fixture
def client(app):
    with TestClient(app) as c:  # keeps the event loop alive: sessions run as background tasks
        yield c
