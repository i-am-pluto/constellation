import os
import shutil
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import agents, onboarding
from constellation.graph.migrate import run_migrations
from constellation.harness.onboarding.tools import onboarding_registry
from constellation.harness.privacy import GraphGrantStore, PrivacyGate
from constellation.harness.stub import StubRuntime, StubStep

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "sample-app"
DB_URL = os.environ.get("E2E_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55443/constellation_test")
APP_ID = "application:sample-app"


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
    agents._default_store = None
    return db_url


def stub_steps(app_id=APP_ID):
    return [
        StubStep(tool="graph_upsert_node", args={
            "id": "party:team-sample", "type": "party", "name": "team-sample", "props": {"kind": "team"},
            "confidence": 0.6, "path": "read/CODEOWNERS"}),
        StubStep(tool="graph_upsert_edge", args={
            "type": "owned_by", "src": app_id, "dst": "party:team-sample", "confidence": 0.6,
            "path": "read/CODEOWNERS"}),
        StubStep(tool="graph_upsert_node", args={
            "id": "connector:logs_search-opensearch", "type": "connector", "name": "opensearch",
            "props": {"category": "logs_search", "subtype": "opensearch", "endpoint_ref": "OPENSEARCH_URL"},
            "confidence": 0.5, "path": "infer"}),
        StubStep(tool="graph_upsert_edge", args={
            "type": "logs_in", "src": app_id, "dst": "connector:logs_search-opensearch", "confidence": 0.5,
            "props": {"index_pattern": "sample-*"}, "path": "infer"}),
        StubStep(tool="graph_upsert_node", args={
            "id": "connector:communication-slack", "type": "connector", "name": "slack",
            "props": {"category": "communication", "subtype": "slack", "endpoint_ref": "SLACK_TOKEN_REF"},
            "confidence": 0.5, "path": "infer"}),
        StubStep(tool="call_connector", args={
            "app_id": app_id, "connector_id": "connector:communication-slack", "method": "read", "args": {}}),
    ]


@pytest.fixture
def app(empty_db, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", empty_db)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(FIXTURE.parent))  # sessions only accept paths under it
    monkeypatch.setenv("DEVEX_AI_GATEWAY_TOKEN", "fake-test-value")  # makes model_access().ok; no call is made
    app = create_app()  # runs migrations on the empty database
    graph = app.state.graph_service
    gate = PrivacyGate(GraphGrantStore(graph))
    runtime = StubRuntime(onboarding_registry(graph, model_id="stub", gate=gate), stub_steps())
    app.state.runtime_class = lambda registry: StubRuntime(registry, stub_steps())  # per-job runtime (has ask_user)
    app.dependency_overrides[agents.get_harness_runtime] = lambda: runtime
    app.dependency_overrides[onboarding.get_privacy_gate] = lambda: gate
    app.state.test_runtime = runtime
    return app


@pytest.fixture
def client(app):
    with TestClient(app) as c:  # keeps the event loop alive: sessions run as background tasks
        yield c


@pytest.fixture
def plugins_copy(tmp_path):
    """Copy of the shipped plugins dir plus a dummy plugin dropped in; no core file is edited."""
    from constellation.connectors.registry import DEFAULT_PLUGINS_DIR

    dst = tmp_path / "plugins"
    shutil.copytree(DEFAULT_PLUGINS_DIR, dst, ignore=shutil.ignore_patterns("__pycache__"))
    d = dst / "logs_search" / "dummy"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(
        "from constellation.connectors.base import SubtypePlugin\n"
        "from constellation.connectors.categories.logs_search.interface import LogsSearch\n\n\n"
        "class Dummy(SubtypePlugin, LogsSearch):\n"
        "    category = 'logs_search'\n    subtype = 'dummy'\n\n"
        "    def search(self, scope, query, since=None, until=None, limit=100):\n        return []\n\n"
        "    def raw_query(self, body):\n        return {}\n")
    (d / "SKILL.md").write_text("Dummy subtype skill.\n")
    return dst
