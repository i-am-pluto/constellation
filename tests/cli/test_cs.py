"""The browserless client dev/cs.py against the real app (uvicorn thread on an ephemeral port), with the scripted
layer-2 runtime from tests/e2e/conftest.py. The gap flow mirrors docs/human-timing.md: find a gap, fix it,
see the gap count drop. No model is called."""
import importlib.util
import json
import socket
import threading
import time
from pathlib import Path

import psycopg
import pytest
import uvicorn

from tests.e2e.conftest import APP_ID, CONN, DB_URL, FIXTURE, fresh_app, onboarding_script
from tests.e2e.test_session_flow import wait_for

CS_PATH = Path(__file__).resolve().parents[2] / "dev" / "cs.py"
_spec = importlib.util.spec_from_file_location("cs", CS_PATH)
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)
EDGE_ID = f"logs_in:{APP_ID}>{CONN}"


@pytest.fixture
def server(monkeypatch, request):
    """Fresh DB, real app served over HTTP; param = whether layer 2 asks a question (default yes)."""
    ask = getattr(request, "param", True)
    try:
        with psycopg.connect(DB_URL, autocommit=True) as c:
            c.execute("DROP SCHEMA public CASCADE")
            c.execute("CREATE SCHEMA public")
    except psycopg.OperationalError as e:
        pytest.fail(f"test Postgres not reachable: {e}")  # skips count as failures
    from constellation.agents.runs import dependencies as agent_dependencies
    agent_dependencies._default_store = None
    app = fresh_app(monkeypatch, DB_URL, scripts=[onboarding_script(ask=ask) for _ in range(2)])
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    srv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    t = threading.Thread(target=lambda: srv.run(sockets=[sock]), daemon=True)
    t.start()
    wait_for(lambda: srv.started, 30)
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setenv("CONSTELLATION_URL", url)
    yield app, url
    srv.should_exit = True
    t.join(15)


def run(capsys, *argv):
    code = cs.main(list(argv))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def jrun(capsys, *argv):
    code, out, err = run(capsys, "--json", *argv)
    return code, json.loads(out), err


def start(capsys, path=str(FIXTURE)):
    code, d, _ = jrun(capsys, "start", "sample-app", path)
    assert code == 0
    return d["job_id"]


def test_usage_and_unreachable(capsys, monkeypatch):
    with pytest.raises(SystemExit) as e:
        cs.main(["nope"])
    assert e.value.code == 2
    code, _, err = run(capsys, "--url", "http://127.0.0.1:9", "health")
    assert code == 1
    code, _, err = run(capsys, "--url", "http://127.0.0.1:9", "answer", "gap:x")
    assert code == 2 and "accept|reject|edit" in err


def test_health_and_start_errors(server, capsys):
    code, d, _ = jrun(capsys, "health")
    assert code == 0 and d["app"] == {"status": "ok"} and d["migrations"]["ok"] and d["model_access"]["status"] == "unknown"
    code, _, err = run(capsys, "start", "x", "/etc")
    assert code == 1 and "path_outside_repos" in err
    code, _, err = run(capsys, "status", "nope")
    assert code == 1 and "session_not_found" in err


@pytest.mark.parametrize("server", [True], indirect=True)
def test_start_watch_until_wait_answer_resume_exit_codes(server, capsys):
    app, _ = server
    job = start(capsys)
    code, out, _ = run(capsys, "watch", job, "--until-wait", "--timeout", "60")
    assert code == 3
    assert f"ask:{job}:1" in out and "question" in out and "Does sample-app log to OpenSearch?" in out
    code, out, _ = run(capsys, "status", job)
    assert code == 3 and f"ask:{job}:1" in out  # an open question means "waiting", whether or not the run ended
    code, out, _ = run(capsys, "questions", "--job", job)
    assert code == 0 and f"ask:{job}:1" in out
    code, d, _ = jrun(capsys, "answer", f"ask:{job}:1", "accept")
    assert code == 0 and d["question"]["status"] == "answered"
    code, out, _ = run(capsys, "answer", f"ask:{job}:1", "accept")
    assert code == 1 and out == ""  # closed: error on stderr
    code, out, _ = run(capsys, "watch", job, "--timeout", "60")
    assert code == 0 and out.splitlines()[-1].startswith("result: end")
    edge = app.state.graph_service.get_edge(EDGE_ID)
    assert edge.locked and edge.confidence == 1.0 and edge.source == "user:local"
    code, _, err = run(capsys, "resume", job)
    assert code == 1 and "not_resumable" in err
    code, out, _ = run(capsys, "watch", job, "--after", "2")
    assert code == 0 and "   1 " not in out  # replay honoured --after


@pytest.mark.parametrize("server", [False], indirect=True)
def test_gap_flow_mirrors_human_timing(server, capsys):
    """docs/human-timing.md steps: find an amber (gap) node, answer its question, see the gap count drop."""
    app, _ = server
    job = start(capsys)
    code, out, _ = run(capsys, "watch", job, "--timeout", "60")
    assert code == 0
    t0 = time.monotonic()
    code, d, _ = jrun(capsys, "gaps", APP_ID)
    assert code == 0 and d["gap_count"] >= 1 and d["total_gaps"] >= 1
    by_id = {x["id"]: x for x in d["gap_nodes"] + d["low_edges"]}
    cq = f"confirm:{EDGE_ID}"
    assert by_id[EDGE_ID]["low"] and by_id[EDGE_ID]["question_ids"] == [cq]
    assert by_id[CONN]["low"] and by_id[CONN]["question_ids"] == []  # amber node, no question of its own
    code, out, _ = run(capsys, "gaps", APP_ID)
    assert cq in out and "elapsed:" in out
    before_total = d["total_gaps"]

    code, fx, _ = jrun(capsys, "fix-gap", cq, "accept")
    assert code == 0, fx
    assert fx["target"] == {"kind": "edge", "id": EDGE_ID}
    assert fx["before"]["confidence"] == 0.5 and fx["after"]["confidence"] == 1.0 and fx["after"]["locked"]
    assert fx["gap_count_dropped"] and fx["after"]["total_gaps"] == before_total - 1
    code, out, _ = run(capsys, "gaps", APP_ID)
    assert EDGE_ID not in out
    total = time.monotonic() - t0
    with capsys.disabled():
        print(f"\ngaps + fix-gap + gaps wall clock: {total:.2f}s (elapsed_s in fix-gap: {fx['elapsed_s']})")
    assert total < 60

    code, out, _ = run(capsys, "fix-gap", cq, "accept")
    assert code == 1  # already closed: not an open question

    # a gap question with a suggestion-less proposal needs edit; a reject dismisses and drops the gap
    code, qs, _ = jrun(capsys, "questions", "--app", APP_ID)
    gap_ids = [x["id"] for x in qs if x["id"].startswith("gap:")]
    assert gap_ids
    code, fx2, _ = jrun(capsys, "fix-gap", gap_ids[0], "reject")
    assert code == 0 and fx2["gap_count_dropped"] and fx2["question_status"] == "dismissed"
    code, fx3, _ = jrun(capsys, "fix-gap", gap_ids[1], "edit", "--value", json.dumps({"dst": CONN}))
    assert code == 0 and fx3["after"]["exists"] and fx3["after"]["confidence"] == 1.0 and fx3["target"]["kind"] == "edge"
    code, text, _ = run(capsys, "fix-gap", gap_ids[2], "edit", "--value", "{bad")
    assert code == 2


@pytest.mark.parametrize("server", [False], indirect=True)
def test_graph_outline_and_transcript(server, capsys):
    job = start(capsys)
    run(capsys, "watch", job, "--timeout", "60")
    code, out, _ = run(capsys, "graph", APP_ID)
    assert code == 0 and f"{APP_ID} -[logs_in]-> {CONN}" in out and "LOW" in out and "locked" in out
    code, out, _ = run(capsys, "job-transcript", job)
    assert code == 0 and "row(s)" in out
    code, _, err = run(capsys, "transcript", "nope")
    assert code == 1 and "404" in err


@pytest.mark.parametrize("server", [True], indirect=True)
def test_verify_exit_3_then_auto_accept(server, capsys):
    code, out, _ = run(capsys, "verify", "sample-app", str(FIXTURE), "--timeout", "60")
    assert code == 3 and "WAITING FOR USER" in out and "cs.py answer ask:" in out and "Gaps (" in out
    assert "AUTO-ACCEPT" not in out
    code, out, _ = run(capsys, "verify", "sample-app", str(FIXTURE), "--auto-accept", "--timeout", "60")
    assert code == 0 and "AUTO-ACCEPT (unattended" in out and "verify result: OK" in out and "Gaps (" in out
    assert "state=completed" in out


def test_scrub_applied(capsys):
    assert "REDACTED" in cs.scrub("token=abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGH")
    assert "REDACTED" in cs.scrub({"a": ["Bearer abcdefghijkl"]})["a"][0]
