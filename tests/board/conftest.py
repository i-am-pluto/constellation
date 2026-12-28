import os

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.board import routes as board_routes
from constellation.graph.model import dependencies as graph_dependencies
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.models import Node, NodeType
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore

DB_URL = os.environ.get(
    "BOARD_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55438/constellation_test",
)


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def svc(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(db_url))


@pytest.fixture
def seeded(svc):
    for nid, t in (("application:pay", NodeType.APPLICATION), ("repository:mono", NodeType.REPOSITORY),
                   ("connector:tracker", NodeType.CONNECTOR)):
        svc.upsert_node(Node(id=nid, type=t, name=nid.split(":")[1], source="scanner:test", confidence=0.9),
                        actor="scanner:test")
    return svc


@pytest.fixture
def client(seeded):
    app = FastAPI()
    app.include_router(board_routes.router)
    app.dependency_overrides[graph_dependencies.get_graph_service] = lambda: seeded
    return TestClient(app)
