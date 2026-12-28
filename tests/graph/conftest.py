import os

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore

DB_URL = os.environ.get(
    "GRAPH_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55433/constellation_test",
)


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def store(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    return PostgresGraphStore(db_url)


@pytest.fixture
def svc(store):
    return GraphService(store)
