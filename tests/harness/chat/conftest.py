import os

import psycopg
import pytest

from constellation.graph.migrate import run_migrations
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore

ADMIN = os.environ.get("CHAT_TEST_ADMIN_URL", "postgresql://postgres:constellation_test@127.0.0.1:55442/postgres")
DB_URL = ADMIN.rsplit("/", 1)[0] + "/constellation_t121"


@pytest.fixture(scope="session")
def db_url():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = 'constellation_t121'").fetchone():
            c.execute("CREATE DATABASE constellation_t121")
    run_migrations(DB_URL)
    return DB_URL


@pytest.fixture
def svc(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE jobs, scan_state, answers, questions, agent_runs, agent_defs, graph_events,"
                  " job_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(db_url))
