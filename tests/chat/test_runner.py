"""One chat turn is one harness run: it streams, it resumes the chat's session, and proposals never block it."""

from __future__ import annotations

import asyncio

from constellation.graph.model.models import Node

USER = "user:test"


def new_chat(env, application_id=None):
    return env["jobs"].create(kind="chat", subject_id=application_id, params={"title": "t"}, layers=(),
                              status="idle")


def turn(env, chat_id, text, script):
    env["runtime"].scripts.append(script)
    t = env["runner"].begin_turn(chat_id, text)
    asyncio.run(env["runner"].run_turn(chat_id, t))


def events(env, chat_id, *types):
    return [(e.type.value, e.payload) for e in env["events"].list_after(chat_id, 0)
            if not types or e.type.value in types]


def test_turn_streams_deltas_then_message(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "hi", [("delta", "Hel"), ("delta", "lo")])
    got = events(chat_env, chat.id, "message_delta", "message")
    assert got == [("message_delta", {"text": "Hel"}), ("message_delta", {"text": "lo"}),
                   ("message", {"role": "agent", "text": "Hello"})]
    assert chat_env["jobs"].get(chat.id).status == "idle"


def test_second_turn_resumes_session(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "one", [("delta", "a")])
    turn(chat_env, chat.id, "two", [("delta", "b")])
    first, second = chat_env["runtime"].requests
    assert (first.resume, first.session_id) == (False, None)
    assert (second.resume, second.session_id) == (True, "session-1")
    assert chat_env["jobs"].get(chat.id).params["harness_session_id"] == "session-1"
    assert "two" in second.prompt and "one" not in second.prompt  # history lives in the session, not the prompt


def test_failed_resume_starts_a_fresh_session(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "one", [("delta", "a")])
    chat_env["runtime"].scripts.append([("fail", "No conversation found with session ID")])
    turn(chat_env, chat.id, "two", [("delta", "b")])
    requests = chat_env["runtime"].requests
    assert [r.resume for r in requests] == [False, True, False]
    assert events(chat_env, chat.id, "message")[-1][1]["text"] == "b"


def test_other_resume_failures_keep_the_conversation(chat_env):
    """An outage is not a lost session: retrying in a new, empty session would silently forget the chat."""
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "one", [("delta", "a")])
    chat_env["runtime"].scripts.append([("fail", "API overloaded")])
    turn(chat_env, chat.id, "two", [])
    assert [r.resume for r in chat_env["runtime"].requests] == [False, True]
    assert chat_env["jobs"].get(chat.id).params["harness_session_id"] == "session-1"
    assert "overloaded" in events(chat_env, chat.id, "error")[-1][1]["message"]


def test_failed_fresh_session_keeps_the_old_id(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "one", [("delta", "a")])
    chat_env["runtime"].scripts += [[("fail", "No conversation found with session ID")], [("fail", "API down")]]
    turn(chat_env, chat.id, "two", [])
    assert chat_env["jobs"].get(chat.id).params["harness_session_id"] == "session-1"


def test_proposal_does_not_block_turn(chat_env):
    g = chat_env["graph"]
    g.upsert_node(Node(id="application:pay", type="application", name="pay", confidence=1, source=USER), actor=USER)
    chat = new_chat(chat_env, "application:pay")
    spec = {"id": "party:payments", "type": "party", "name": "payments", "props": {"kind": "team"}}
    turn(chat_env, chat.id, "who owns pay?", [
        ("tool", "propose_graph_change", {"kind": "node", "spec": spec, "reason": "README says so"}),
        ("delta", "I proposed the payments team.")])
    kinds = [t for t, _ in events(chat_env, chat.id)]
    assert kinds.index("proposal") < kinds.index("message") < kinds.index("turn", kinds.index("message"))
    [(_, card)] = events(chat_env, chat.id, "proposal")
    assert card["kind"] == "graph_change" and card["payload"]["spec"] == spec and card["reason"] == "README says so"
    assert chat_env["services"].proposals.get(card["id"]).status == "pending"
    assert chat_env["jobs"].get(chat.id).status == "idle"


def test_decided_proposals_reported_next_turn(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "add it", [
        ("tool", "propose_graph_change", {"kind": "node",
                                          "spec": {"id": "party:a", "type": "party", "name": "a",
                                                   "props": {"kind": "team"}},
                                          "reason": "r"})])
    [(_, card)] = events(chat_env, chat.id, "proposal")
    asyncio.run(chat_env["runner"].decide(chat.id, card["id"], "reject", None, by="local"))
    assert events(chat_env, chat.id, "proposal_decided")[0][1]["status"] == "rejected"
    turn(chat_env, chat.id, "next", [("delta", "ok")])
    turn(chat_env, chat.id, "again", [("delta", "ok")])
    second, third = chat_env["runtime"].requests[1:]
    assert card["id"] in second.prompt and "rejected" in second.prompt
    assert card["id"] not in third.prompt  # reported once


def test_not_ready_harness_message(chat_env):
    chat_env["runtime"].ready = False
    chat = new_chat(chat_env)
    t = chat_env["runner"].begin_turn(chat.id, "hi")
    asyncio.run(chat_env["runner"].run_turn(chat.id, t))
    [(_, msg)] = events(chat_env, chat.id, "message")
    assert msg["code"] == "harness_not_ready" and "claude" in msg["text"]
    assert chat_env["runtime"].requests == [] and chat_env["jobs"].get(chat.id).status == "idle"


def test_run_failure_is_an_error_event(chat_env):
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "hi", [("fail", "budget exceeded")])
    [(_, err)] = events(chat_env, chat.id, "error")
    assert err["code"] == "harness_failed" and "budget" in err["message"]
    assert chat_env["jobs"].get(chat.id).status == "idle"


def test_restart_sweep_moves_running_chat_to_idle_with_error(chat_env):
    chat = new_chat(chat_env)
    chat_env["runner"].begin_turn(chat.id, "hi")  # never run: the process "died"
    assert chat.id in chat_env["jobs"].sweep_interrupted()
    assert chat_env["jobs"].get(chat.id).status == "idle"
    assert events(chat_env, chat.id, "error")[-1][1]["code"] == "interrupted"
