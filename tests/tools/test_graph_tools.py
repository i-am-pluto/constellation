"""Tool handlers called directly (the MCP transport is covered in test_server.py)."""

from __future__ import annotations

import pytest

from constellation.graph.model.models import Edge, Node
from constellation.workflows.tools.models import RunContext, ToolCall
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.catalog import tools_for
from constellation.workflows.tools.graph_tools import create_question, explain, get_application, list_gaps
from constellation.workflows.tools.proposal_tools import propose_answer, show_in_graph
from constellation.workflows.tools.scan_tools import read_repo_file, start_scan

SCANNER = "scanner:test"
CHAT = RunContext(run_id="r", chat_id="chat-1")


def seed(graph):
    graph.upsert_node(Node(id="application:pay", type="application", name="pay", confidence=0.9, source=SCANNER),
                      actor=SCANNER)
    graph.upsert_node(Node(id="party:alice", type="party", name="alice", props={"kind": "person"},
                           confidence=0.4, source="model:claude:infer"), actor="model:claude:infer")
    graph.upsert_edge(Edge(type="owned_by", src="application:pay", dst="party:alice", confidence=0.4,
                           source="model:claude:infer"), actor="model:claude:infer")


def run(live, handler, args, context=CHAT):
    return handler(ToolCall(live["services"], context, args))


def test_get_application_lists_neighbours(live, clean):
    seed(live["graph"])
    out = run(live, get_application, {"app_id": "application:pay"})
    assert out["counts"] == {"party": 1}
    assert out["neighbours"][0]["id"] == "party:alice" and out["neighbours"][0]["direction"] == "out"
    with pytest.raises(ToolFailure, match="search_graph"):
        run(live, get_application, {"app_id": "application:nope"})


def test_explain_reports_source_kind_and_history(live, clean):
    seed(live["graph"])
    out = run(live, explain, {"id": "party:alice"})
    assert out["source_kind"] == "model" and out["history"][0]["action"] == "create"


def test_list_gaps_scoped_to_application(live, clean):
    seed(live["graph"])
    live["graph"].upsert_node(Node(id="application:other", type="application", name="other", confidence=0.3,
                                   source=SCANNER), actor=SCANNER)
    ids = {g["id"] for g in run(live, list_gaps, {"app_id": "application:pay"})}
    assert "party:alice" in ids and "application:other" not in ids


def test_create_question_does_not_wait_and_dedupes(live, clean):
    first = run(live, create_question, {"text": "Who is on call for pay?", "subject_id": "application:pay"})
    again = run(live, create_question, {"text": "Who is on call for pay?", "subject_id": "application:pay"})
    assert first["status"] == "open" and first["question_id"] == again["question_id"]


def test_propose_answer_needs_open_question(live, clean):
    qid = run(live, create_question, {"text": "Is alice the owner?", "subject_id": "party:alice"})["question_id"]
    out = run(live, propose_answer, {"question_id": qid, "action": "accept", "reason": "README says so"})
    assert live["services"].proposals.get(out["proposal_id"]).payload["question_id"] == qid
    with pytest.raises(ToolFailure, match="no question"):
        run(live, propose_answer, {"question_id": "ask:none:1", "action": "accept", "reason": ""})


def test_show_in_graph_reports_missing(live, clean):
    seed(live["graph"])
    assert run(live, show_in_graph, {"node_ids": ["application:pay", "nope"]}) == {
        "show": ["application:pay"], "missing": ["nope"]}


def test_read_repo_file_stays_inside_the_checkout(live, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("# pay\napi_key=abcdefghijklmnop\n")
    (tmp_path / "secret.txt").write_text("outside")
    (repo / "link").symlink_to(tmp_path / "secret.txt")
    context = RunContext(run_id="r", job_id="j", repo_root=str(repo))
    out = run(live, read_repo_file, {"path": "README.md"}, context)
    assert out["text"].startswith("# pay") and "abcdefghijklmnop" not in out["text"]
    for escape in ("../secret.txt", "link", "/etc/passwd"):
        with pytest.raises(ToolFailure, match="outside"):
            run(live, read_repo_file, {"path": escape}, context)


def test_start_scan_without_scanner_fails_politely(live):
    with pytest.raises(ToolFailure, match="not available"):
        run(live, start_scan, {"path": "/repos/x"})


def test_tool_sets_by_run_kind():
    chat = {t.name for t in tools_for(CHAT)}
    onboarding = {t.name for t in tools_for(RunContext(run_id="r", job_id="j", repo_root="/r",
                                                       may_write_model_facts=True))}
    assert {"propose_graph_change", "start_scan", "show_in_graph"} <= chat
    assert not {"record_model_fact", "read_repo_file"} & chat
    assert {"record_model_fact", "read_repo_file", "create_question"} <= onboarding
    assert not {"propose_graph_change", "start_scan"} & onboarding
