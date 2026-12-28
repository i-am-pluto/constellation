"""Seed a database for screenshots by calling the real services (importer, QuestionService, POST /api/tasks).

Only the two session jobs and their events are written with SQL: there is no session service yet (T92/T97), and
fixed job ids are needed so screenshot names stay stable. Dev only; never imported by the runtime.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from constellation.shared.redaction import scrub_obj

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "fixtures" / "sample-app"
APP_NAME = "sample-app"
FINISHED_JOB = "sess-finished-0001"
WAITING_JOB = "sess-waiting-0002"
LAYERS = ("layer1_scan", "layer2_infer", "layer3_questions")

FINISHED_EVENTS = [
    ("state", {"status": "running"}),
    ("layer", {"name": "layer1_scan", "status": "succeeded", "counts": {"nodes": 12, "edges": 14}}),
    ("message", {"role": "agent", "text": "Found a Dockerfile and a CODEOWNERS file."}),
    ("tool", {"name": "read_file", "summary": "read CODEOWNERS (12 lines)"}),
    ("question", {"question_id": f"ask:{FINISHED_JOB}:1", "kind": "confirm_fact",
                  "text": "Is team-sample the owner of this service?",
                  "proposed": {"edge": {"type": "owned_by", "src": "application:sample-app", "dst": "party:team-sample"}},
                  "target_id": "application:sample-app"}),
    ("answer", {"question_id": f"ask:{FINISHED_JOB}:1", "action": "accept", "value": None}),
    ("question", {"question_id": f"ask:{FINISHED_JOB}:2", "kind": "free_text",
                  "text": "Which channel should alerts go to?", "proposed": {}, "target_id": "application:sample-app"}),
    ("layer", {"name": "layer3_questions", "status": "succeeded", "counts": {"questions": 2}}),
    ("state", {"status": "completed"}),
]
WAITING_EVENTS = [
    ("state", {"status": "running"}),
    ("layer", {"name": "layer1_scan", "status": "succeeded", "counts": {"nodes": 12, "edges": 14}}),
    ("message", {"role": "agent", "text": "I need to confirm who owns this service."}),
    ("question", {"question_id": f"ask:{WAITING_JOB}:1", "kind": "confirm_fact",
                  "text": "Is team-sample the owner of this service?",
                  "proposed": {"edge": {"type": "owned_by", "src": "application:sample-app", "dst": "party:team-sample"}},
                  "target_id": "application:sample-app"}),
]


def _insert_job(conn, job_id: str, statuses: tuple[str, str], layer_status: list[str], app_id: str,
                repo_id: str, warnings: list[str]) -> str:
    """Insert a job row with the wanted status; fall back to the pre-007 status word if the check rejects it."""
    steps = [{"name": n, "status": s, "counts": {}, "error": None} for n, s in zip(LAYERS, layer_status)]
    params = {"name": APP_NAME, "path": str(SAMPLE), "app_id": app_id, "repo_id": repo_id}
    for status in statuses:
        try:
            conn.execute("INSERT INTO jobs (id, kind, status, subject_id, params, steps) VALUES (%s,'onboard',%s,%s,%s,%s)"
                         " ON CONFLICT (id) DO NOTHING", (job_id, status, app_id, Jsonb(params), Jsonb(steps)))
            return status
        except psycopg.errors.CheckViolation:
            warnings.append(f"jobs.status {status!r} rejected by the current schema (migration 007 not applied)")
    raise RuntimeError(f"could not insert job {job_id}")


def _insert_events(conn, job_id: str, events: list[tuple[str, dict]], warnings: list[str]) -> None:
    if conn.execute("SELECT to_regclass('public.job_events')").fetchone()[0] is None:
        warnings.append("table job_events does not exist (migration 007 not applied): sessions have no events")
        return
    for seq, (typ, payload) in enumerate(events, 1):
        conn.execute("INSERT INTO job_events (job_id, seq, type, payload) VALUES (%s,%s,%s,%s)"
                     " ON CONFLICT DO NOTHING", (job_id, seq, typ, Jsonb(scrub_obj(payload))))


def seed(database_url: str) -> dict:
    """Populate `database_url` (already migrated by create_app). Returns ids plus any warnings."""
    from constellation.api.app import create_app
    from constellation.agents.sessions.jobs import JobStore
    from constellation.agents.onboarding.orchestrator import Onboarding
    from constellation.agents.onboarding.seeding import seed_graph
    from constellation.agents.questions.models import Answer
    from constellation.agents.questions.service import QuestionService
    from constellation.graph.scanners.registry import discover
    from constellation.agents.runs import dependencies as agent_dependencies
    from constellation.graph.model.models import Edge, EdgeType, Node, NodeType

    os.environ["DATABASE_URL"] = database_url
    app = create_app()  # runs migrations and builds app.state.graph_service on settings.database_url
    graph = app.state.graph_service
    warnings: list[str] = []

    # Layer 1 through the real orchestrator code and importer (no model call, no layer 2).
    app_id, repo_id = seed_graph(graph, name=APP_NAME, user="local", path=str(SAMPLE), repo_url=None,
                                 aliases=[SAMPLE.name])
    onboarding = Onboarding(graph=graph, agents=agent_dependencies.get_agent_store(), runtime=None,
                            jobs=JobStore(database_url),
                            services=app.state.tool_services, tokens=app.state.run_tokens,
                            base_url="http://constellation.local", scanners=discover())
    counts, errors = onboarding.scan_layer.scan({"name": APP_NAME, "path": str(SAMPLE), "app_id": app_id, "repo_id": repo_id,
                                       "aliases": [SAMPLE.name]})
    if errors:
        warnings.append(f"layer 1 errors: {errors}")

    # One low-confidence, model-sourced fact (what layer 2 would write), so there is a `confirm:` question.
    src = "model:claude:infer"
    graph.upsert_node(Node(id="connector:logs-opensearch", type=NodeType.CONNECTOR, name="opensearch",
                           props={"category": "logs", "subtype": "opensearch", "endpoint_ref": "OPENSEARCH_URL"},
                           confidence=0.5, source=src), actor=src)
    graph.upsert_edge(Edge(type=EdgeType.LOGS_IN, src=app_id, dst="connector:logs-opensearch", confidence=0.5,
                           props={"index_pattern": "sample-*"}, source=src), actor=src)

    qs = QuestionService(graph)
    qs.regenerate()

    client = TestClient(app)
    for title, key in (("Add readiness probe to the sample deployment", "t94-task-1"),
                       ("Document the on-call rota", "t94-task-2")):
        r = client.post("/api/tasks", headers={"X-User-Id": "local"}, json={
            "title": title, "source": "t94-seed", "dedupe_key": key, "linked": [app_id],
            "evidence": "Seeded for UI review."})
        if r.status_code not in (200, 201):
            warnings.append(f"POST /api/tasks {key}: {r.status_code} {r.text[:120]}")

    with psycopg.connect(database_url, autocommit=True) as conn:
        fin = _insert_job(conn, FINISHED_JOB, ("completed", "succeeded"), ["succeeded"] * 3, app_id, repo_id, warnings)
        wai = _insert_job(conn, WAITING_JOB, ("running",), ["succeeded", "running", "pending"],
                          app_id, repo_id, warnings)
        _insert_events(conn, FINISHED_JOB, FINISHED_EVENTS, warnings)
        _insert_events(conn, WAITING_JOB, WAITING_EVENTS, warnings)
        for qid, job, text in ((f"ask:{FINISHED_JOB}:1", FINISHED_JOB, "Is team-sample the owner of this service?"),
                               (f"ask:{FINISHED_JOB}:2", FINISHED_JOB, "Which channel should alerts go to?"),
                               (f"ask:{WAITING_JOB}:1", WAITING_JOB, "Is team-sample the owner of this service?")):
            conn.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                         " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                         (qid, f"{app_id}/session", app_id, text, Jsonb({"mode": "session", "job_id": job}), 0.6))
    qs.answer(Answer(question_id=f"ask:{FINISHED_JOB}:1", action="accept", answered_by="local"))

    with psycopg.connect(database_url) as conn:
        n = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        summary = {
            "applications": n("SELECT count(*) FROM nodes WHERE type='application' AND NOT tombstoned"),
            "deployments": n("SELECT count(*) FROM nodes WHERE type='deployment' AND NOT tombstoned"),
            "low_confidence_facts": n("SELECT (SELECT count(*) FROM nodes WHERE confidence<0.7 AND NOT tombstoned)"
                                      " + (SELECT count(*) FROM edges WHERE confidence<0.7 AND NOT tombstoned)"),
            "open_gap_questions": n("SELECT count(*) FROM questions WHERE status='open' AND id LIKE 'gap:%'"),
            "tasks": n("SELECT count(*) FROM nodes WHERE type='task'"),
            "sessions": n("SELECT count(*) FROM jobs"),
        }
    return {"app_id": app_id, "finished_job": FINISHED_JOB, "waiting_job": WAITING_JOB,
            "job_statuses": {FINISHED_JOB: fin, WAITING_JOB: wai}, "scan_counts": counts, "summary": summary,
            "warnings": warnings}


if __name__ == "__main__":
    print(json.dumps(seed(sys.argv[1]), indent=2, default=str))
