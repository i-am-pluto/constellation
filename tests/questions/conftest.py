import os

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.graph.model import dependencies as graph_dependencies
from constellation.workflows.questions import routes as question_routes
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.workflows.questions.service import QuestionService

DB_URL = os.environ.get(
    "QUESTIONS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55434/constellation_test",
)


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def svc(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE answers, questions, graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(db_url))


@pytest.fixture
def qs(svc):
    return QuestionService(svc)


@pytest.fixture
def client(svc):
    app = FastAPI()
    app.include_router(question_routes.router)
    app.dependency_overrides[graph_dependencies.get_graph_service] = lambda: svc
    return TestClient(app)
