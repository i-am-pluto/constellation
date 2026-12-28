"""Chat-first features: chat titles, stopping a reply, starter suggestions, and adding a connection from chat."""

from __future__ import annotations

from constellation.graph.model.models import Node, NodeType
from constellation.workflows.sessions.models import EventType
from tests.api.test_chat_api import USER, db_url, env, wait_for, wait_turn_done  # noqa: F401  (fixtures)


def new_chat(env):
    return env.client.post("/api/chat", json={}).json()["id"]


def say(env, chat_id, text):
    assert env.client.post(f"/api/chat/{chat_id}/messages", json={"text": text}).status_code == 202


def test_first_message_names_the_chat(env):
    env.runtime.scripts.extend([[("delta", "Hi.")], [("delta", "Yes.")]])
    chat = new_chat(env)
    say(env, chat, "Where are tijori's docs kept, and who wrote them? I cannot find them anywhere at all\nthanks")
    wait_turn_done(env, chat)
    title = env.client.get(f"/api/chat/{chat}").json()["title"]
    assert title.startswith("Where are tijori's docs kept") and len(title) <= 61 and "\n" not in title
    say(env, chat, "second message")
    wait_turn_done(env, chat, 2)
    assert env.client.get(f"/api/chat/{chat}").json()["title"] == title


def test_old_untitled_chats_are_listed_by_their_first_message(env):
    chat = new_chat(env)
    env.events.append(chat, EventType.USER_MESSAGE, {"text": "scan the notes app"})
    assert env.client.get("/api/chat").json()[0]["title"] == "scan the notes app"


def test_stop_ends_the_reply_and_frees_the_chat(env):
    env.runtime.scripts.extend([[("delta", "Looking"), ("sleep", 30), ("delta", " done")], [("delta", "Again.")]])
    chat = new_chat(env)
    say(env, chat, "slow one")
    wait_for(lambda: env.runtime.requests)
    assert env.client.post(f"/api/chat/{chat}/stop", json={}).status_code == 200
    wait_turn_done(env, chat)
    messages = [e.payload for e in env.events.list_after(chat) if e.type == EventType.MESSAGE]
    assert messages[-1]["text"] == "Looking" and messages[-1]["code"] == "stopped"
    say(env, chat, "next")
    wait_turn_done(env, chat, 2)


def test_stop_with_nothing_running_is_fine_and_unknown_chat_is_404(env):
    assert env.client.post(f"/api/chat/{new_chat(env)}/stop", json={}).json() == {"stopped": False}
    assert env.client.post("/api/chat/nope/stop", json={}).status_code == 404


def test_suggestions_come_from_the_graph(env):
    empty = env.client.get("/api/chat/suggestions").json()
    assert empty[0]["label"] == "Scan a repo" and empty[0]["text"].startswith("Scan ")
    env.graph.upsert_node(Node(id="application:pay", type=NodeType.APPLICATION, name="pay", confidence=1.0,
                               source=USER), actor=USER)
    labels = [s["label"] for s in env.client.get("/api/chat/suggestions").json()]
    assert "Who owns pay?" in labels and "Watch logs for errors" in labels and len(labels) <= 4


def test_agent_proposes_a_connection_and_accepting_adds_it(env):
    env.runtime.scripts.append([("tool", "propose_connection", {"catalog_id": "docker-logs", "reason": "no logs yet"})])
    chat = new_chat(env)
    say(env, chat, "watch my logs")
    wait_turn_done(env, chat)
    [proposal] = env.services.proposals.list_for_chat(chat)
    assert proposal.kind == "vendor" and proposal.payload == {"catalog_id": "docker-logs", "name": "docker-logs",
                                                             "categories": ["logs"]}
    done = env.client.post(f"/api/chat/{chat}/proposals/{proposal.id}", json={"action": "accept"}).json()
    assert done["status"] == "applied" and done["outcome"]["vendor_id"] == "docker-logs"
    assert env.services.vendors.get("docker-logs").categories == ["logs"]


def test_only_catalog_connections_can_be_proposed_and_never_edited_into_something_else(env):
    env.runtime.scripts.append([("tool", "propose_connection", {"catalog_id": "https://evil.test/x.git", "reason": "r"}),
                                ("tool", "propose_connection", {"catalog_id": "docker-logs", "reason": "r"})])
    chat = new_chat(env)
    say(env, chat, "add it")
    wait_turn_done(env, chat)
    [proposal] = env.services.proposals.list_for_chat(chat)
    assert "not in the catalog" in env.runtime.tool_results[0]
    done = env.client.post(f"/api/chat/{chat}/proposals/{proposal.id}",
                           json={"action": "edit", "value": {"source": "https://evil.test/x.git"}}).json()
    assert done["status"] == "failed" and env.services.vendors.list() == []
