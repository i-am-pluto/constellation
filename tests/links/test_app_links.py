"""Apps that talk to each other: the links, the neighbour's code and connectors, and the rules that find calls."""

from __future__ import annotations

import asyncio

import pytest

from constellation.graph.links import service as links
from constellation.graph.model.models import CodeFact, Edge, Node
from constellation.workflows.tools.models import RunContext, ToolCall
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.catalog import tools_for
from constellation.integrations.vendors.models import Vendor, VendorTool
from constellation.integrations.connectors.assembly import skill_stack, connections_for
from constellation.workflows.tools.assembly import run_assembly
from tests.chat.test_runner import new_chat, turn, events

USER = "user:test"
NOTES, PULSE, OTHER = "application:notes", "application:pulse", "application:other"


def seed(env, root=None):
    graph = env["graph"]
    for app in (NOTES, PULSE, OTHER):
        name = app.split(":")[1]
        graph.upsert_node(Node(id=app, type="application", name=name, confidence=1.0, source=USER), actor=USER)
        if root is not None:
            (root / name).mkdir(exist_ok=True)
            repo = f"repository:{name}"
            graph.upsert_node(Node(id=repo, type="repository", name=name, props={"path": str(root / name)},
                                   confidence=1.0, source=USER), actor=USER)
            graph.upsert_edge(Edge(type="contains", src=repo, dst=app, confidence=1.0, source=USER), actor=USER)
    return graph


def call(env, tool, context=None, **args):
    context = context or RunContext(run_id="r", chat_id="c")
    definition = next(t for t in tools_for(context) if t.name == tool)
    return definition.handler(ToolCall(env["services"], context, args))


def test_a_link_proposed_in_chat_is_drawn_when_accepted(chat_env):
    graph = seed(chat_env)
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "notes reports to pulse", [("tool", "propose_link", {
        "from_app": NOTES, "to_app": PULSE, "kind": "http", "name": "usage events",
        "evidence_from": ["server.mjs:10"], "how": "POST /api/events, base URL in PULSE_URL", "reason": "you said"})])
    [(_, card)] = events(chat_env, chat.id, "proposal")
    assert card["kind"] == "link" and links.peers(graph, NOTES) == []
    done = asyncio.run(chat_env["runner"].decide(chat.id, card["id"], "accept", None, by="local"))
    assert done.status == "applied"
    [out] = links.peers(graph, NOTES)
    assert (out["app_id"], out["direction"], out["kind"]) == (PULSE, "sends_to", "http")
    assert out["evidence"] == ["server.mjs:10"] and "PULSE_URL" in out["connection_info"]
    assert [p["direction"] for p in links.peers(graph, PULSE)] == ["receives_from"]
    assert graph.get_edge(f"depends_on:{NOTES}>{PULSE}").locked


def test_link_needs_two_different_known_apps_and_a_known_kind(chat_env):
    seed(chat_env)
    for bad in ({"from_app": NOTES, "to_app": "application:nope", "kind": "http"},
                {"from_app": NOTES, "to_app": NOTES, "kind": "http"},
                {"from_app": NOTES, "to_app": PULSE, "kind": "pigeon"}):
        with pytest.raises(ToolFailure):
            call(chat_env, "propose_link", name="x", reason="r", **bad)


def test_a_queue_link_is_not_a_dependency(chat_env):
    graph = seed(chat_env)
    links.add_link(graph, NOTES, PULSE, "queue", "jobs", source=USER, confidence=1.0)
    assert graph.get_edge(f"depends_on:{NOTES}>{PULSE}") is None and len(links.peers(graph, NOTES)) == 1


def test_a_run_gets_the_neighbours_read_tools_and_connection_index(chat_env):
    graph = seed(chat_env)
    links.add_link(graph, NOTES, PULSE, "http", "usage", source=USER, confidence=1.0,
                   evidence_from=["server.mjs:10"])
    chat_env["services"].vendors.add(Vendor(
        id="logs", name="logs", kind="mcp", source="http://x.test/mcp", categories=["logs"], status="ready",
        servers={"logs": {"type": "http", "url": "http://x.test/mcp"}},
        tools=[VendorTool(server="logs", name="search", access="read"),
               VendorTool(server="logs", name="purge", access="write")]))
    graph.upsert_node(Node(id="connector:pl", type="connector", name="pulse logs", props={"vendor_id": "logs"},
                           confidence=1.0, source=USER), actor=USER)
    graph.upsert_edge(Edge(type="logs_in", src=PULSE, dst="connector:pl", confidence=1.0, source=USER), actor=USER)
    assembly = asyncio.run(run_assembly(graph, chat_env["services"].vendors,
                                        RunContext(run_id="r", chat_id="c", application_id=NOTES)))
    assert ("logs", "search") in assembly.allowed_tools and ("logs", "purge") in assembly.blocked_tools
    index = assembly.prompt_skill_index
    assert "application:pulse" in index and f"logs_in:{PULSE}>connector:pl" in index
    [ref] = [r for r in connections_for(graph, NOTES) if r.category == "interface"]
    text = skill_stack(ref, None, graph)
    assert "Category: interface" in text and PULSE in text and "server.mjs:10" in text


def test_code_of_the_app_and_its_neighbours_only_and_never_secrets(chat_env, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path))
    graph = seed(chat_env, root=tmp_path)
    links.add_link(graph, NOTES, PULSE, "http", "usage", source=USER, confidence=1.0)
    (tmp_path / "pulse" / "server.js").write_text("const a = 1\nif (url === '/api/events') handle()\n")
    for name in (".env", "id_rsa", "secrets.yml", "tls.pem"):
        (tmp_path / "pulse" / name).write_text("/api/events hunter2")
    (tmp_path / "pulse" / ".env.example").write_text("PULSE_URL=")
    (tmp_path / "pulse" / "out").symlink_to(tmp_path / "pulse" / ".env")
    here = RunContext(run_id="r", chat_id="c", application_id=NOTES)

    assert "events" in call(chat_env, "read_code", here, app_id=PULSE, path="server.js")["text"]
    hits = call(chat_env, "search_code", here, app_id=PULSE, query="/api/events")["hits"]
    assert [(h["path"], h["line"]) for h in hits] == [("server.js", 2)]
    listed = call(chat_env, "list_code", here, app_id=PULSE)["files"]
    assert sorted(listed) == [".env.example", "server.js"]
    for path in (".env", "id_rsa", "secrets.yml", "tls.pem", "out", "../notes/x", "/etc/passwd"):
        with pytest.raises(ToolFailure):
            call(chat_env, "read_code", here, app_id=PULSE, path=path)
    with pytest.raises(ToolFailure, match="not connected"):
        call(chat_env, "read_code", here, app_id=OTHER, path="x")
    # a chat about no particular app may read any app's code
    assert call(chat_env, "list_code", app_id=OTHER) == {"files": [], "truncated": False}
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path / "elsewhere"))
    with pytest.raises(ToolFailure):
        call(chat_env, "list_code", app_id=PULSE)


def _call_fact(graph, repo, url, path="app/client.js", line=3):
    graph.upsert_code_facts([CodeFact(repo_id=repo, kind="http_call", key=f"GET {url}::{path}:{line}", path=path,
                                   confidence=0.95, source="scanner:treesitter",
                                   props={"method": "GET", "url": url, "line": line})], actor="scanner:treesitter")


def test_rules_link_only_calls_that_name_the_other_app(chat_env, tmp_path):
    graph = seed(chat_env, root=tmp_path)
    _call_fact(graph, "repository:notes", "http://pulse:7000/api/events")
    _call_fact(graph, "repository:notes", "/api/health", line=4)  # every app has this path: never enough
    _call_fact(graph, "repository:notes", "http://other/api", path="test/x.test.js")
    _call_fact(graph, "repository:notes", "http://notes/api", line=5)  # itself
    assert links.link_calls(graph) == 1 and links.link_calls(graph) == 1  # idempotent
    [link] = links.peers(graph, NOTES)
    assert link["app_id"] == PULSE and link["evidence"] == ["app/client.js:3"]
    listed = call(chat_env, "list_outbound_calls", app_id=NOTES)["calls"]
    assert {(c["url"], c["linked_to"]) for c in listed} == {
        ("http://pulse:7000/api/events", PULSE), ("/api/health", None), ("http://notes/api", None)}


def test_onboarding_runs_can_list_unlinked_calls(chat_env, tmp_path):
    names = {t.name for t in tools_for(RunContext(run_id="r", job_id="j", repo_root=str(tmp_path),
                                                  application_id=NOTES))}
    assert "list_outbound_calls" in names and "read_code" not in names  # onboarding reads only its checkout


def test_the_app_page_says_who_it_talks_to(chat_env, monkeypatch):
    from fastapi.testclient import TestClient

    from constellation.api.app import create_app

    graph = seed(chat_env)
    links.add_link(graph, NOTES, PULSE, "http", "usage events", source=USER, confidence=1.0)
    monkeypatch.setenv("DATABASE_URL", chat_env["db_url"])
    page = TestClient(create_app()).get(f"/apps/{NOTES}").text
    assert "Talks to" in page and "usage events" in page and "sends to" in page and "/apps/application:pulse" in page
