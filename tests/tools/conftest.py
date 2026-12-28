"""A live Constellation MCP tool server on a free local port, backed by the test Postgres."""

from __future__ import annotations

import os
import socket
import threading
import time

import psycopg
import pytest
import uvicorn
from fastapi import FastAPI

from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.chat.proposals import ProposalService
from constellation.workflows.tools.run_tokens import RunTokens
from constellation.workflows.tools.models import ToolServices
from constellation.workflows.tools.server import mount_tools

DB_URL = os.environ.get("GRAPH_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture(scope="module")
def live(db_url):
    graph = GraphService(PostgresGraphStore(db_url))
    services = ToolServices(graph=graph, questions=QuestionService(graph), proposals=ProposalService(db_url))
    tokens = RunTokens()
    app = FastAPI()
    mount_tools(app, services, tokens)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield {"url": f"http://127.0.0.1:{port}/mcp", "graph": graph, "tokens": tokens, "services": services}
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def clean(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes, proposals RESTART IDENTITY CASCADE")
