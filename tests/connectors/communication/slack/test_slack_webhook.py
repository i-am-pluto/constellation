import json
from datetime import datetime, timezone

import pytest

from constellation.connectors.registry import discover
from constellation.connectors.categories.task_tracking.interface import ConfirmationRequired
from constellation.connectors.mcp_remote import Unavailable
from constellation.connectors.plugins.communication.slack.plugin import READ_TOOLS, SlackPlugin
from constellation.connectors.plugins.communication.webhook.plugin import WebhookError, WebhookPlugin

HOOK_ENV = "FAKE_HOOK"


class Rec:
    """Transport for the webhook plugin: replies from a queue, remembers calls."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, *args):
        self.calls.append(args)
        return self.replies.pop(0)


class FakeMcp:
    """Structure-only fake of the remote MCP client; all content is invented."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def call(self, tool, args=None):
        self.calls.append((tool, args))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return [{"type": "text", "text": r if isinstance(r, str) else json.dumps(r)}]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("FAKE_HOOK", "https://hooks.example.invalid/T000/B000/fake")


def slack(*replies, write=()):
    c, w = FakeMcp(*replies), FakeMcp(*write)
    return SlackPlugin("FAKE_SLACK", client=c, write_client=w), c, w


def test_slack_default_clients_are_allowlisted():
    p = SlackPlugin("FAKE_SLACK")
    assert p._client.allowed_tools == READ_TOOLS and "slack_send_message" not in READ_TOOLS
    assert p._write_client.allowed_tools == frozenset({"slack_send_message"})
    with pytest.raises(PermissionError):
        p._client.call("slack_send_message", {})
    with pytest.raises(PermissionError):
        p.raw({"tool": "slack_send_message", "args": {}})


def test_slack_verify_ok_and_unavailable():
    p, c, _ = slack({"channels": []})
    assert p.verify() == {"ok": True, "detail": {"server": "slack-mcp"}}
    assert c.calls[0][0] == "slack_search_channels"
    p, _, _ = slack(Unavailable("stored login for plugin:slack:slack| has expired; re-authenticate in Claude Code"))
    r = p.verify()
    assert r["ok"] is False and "re-authenticate" in r["detail"]


def test_slack_send_refused_without_confirm():
    p, _, w = slack(write=[{"ok": True}])
    with pytest.raises(ConfirmationRequired):
        p.send({"channel": "C0FAKE"}, "hi")
    assert w.calls == []


def test_slack_send_confirmed_thread():
    p, c, w = slack(write=[{"ok": True, "ts": "1.2"}])
    out = p.send({"channel": "C0FAKE"}, "hi", thread="1.1", confirm=True)
    assert out["thread"] == "1.1" and out["response"]["ts"] == "1.2"
    assert w.calls == [("slack_send_message", {"channel_id": "C0FAKE", "message": "hi", "thread_ts": "1.1"})]
    assert c.calls == []


def test_slack_read_channel_and_thread():
    msgs = {"messages": [{"ts": "5.0", "user": "UFAKE1", "text": "fake text", "extra": 1}]}
    p, c, _ = slack(msgs, msgs)
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert p.read({"channel": "C0FAKE"}, since=since, limit=5) == [
        {"ts": "5.0", "user": "UFAKE1", "text": "fake text", "thread_ts": None}]
    assert c.calls[0][0] == "slack_read_channel" and c.calls[0][1]["limit"] == 5 and "oldest" in c.calls[0][1]
    p.read({"channel": "C0FAKE", "thread": "1.1"})
    assert c.calls[1] == ("slack_read_thread", {"channel_id": "C0FAKE", "message_ts": "1.1", "limit": 100})


def test_slack_read_text_reply_and_empty():
    p, _, _ = slack("fake rendered text", "")
    assert p.read({"channel": "C0FAKE"}) == [{"text": "fake rendered text"}]
    assert p.read({"channel": "C0FAKE"}) == []


def test_slack_raw_read_tool():
    p, c, _ = slack({"channels": [{"id": "C0FAKE"}]})
    assert p.raw({"tool": "slack_search_channels", "args": {"query": "x"}})["channels"][0]["id"] == "C0FAKE"
    assert c.calls[0] == ("slack_search_channels", {"query": "x"})


def test_slack_missing_login_is_clear(tmp_path):
    p = SlackPlugin("FAKE_SLACK")
    p._client._path = tmp_path / "nope.json"
    with pytest.raises(Unavailable, match="no stored login"):
        p.read({"channel": "C0FAKE"})
    assert p.verify()["ok"] is False


def test_webhook_send_raw_verify():
    t = Rec((200, "ok"), (200, {"done": 1}))
    p = WebhookPlugin("FAKE_HOOK", transport=t)
    assert p.verify() == {"ok": True}
    assert t.calls == []  # verify never posts
    assert p.send({"payload": {"channel": "ops"}}, "hello", thread="t1") == {"status": 200, "response": "ok"}
    assert json.loads(t.calls[0][2]) == {"channel": "ops", "text": "hello", "thread": "t1"}
    assert p.raw({"json": {"blocks": []}})["response"] == {"done": 1}
    assert json.loads(t.calls[1][2]) == {"blocks": []}


def test_webhook_errors(monkeypatch):
    p = WebhookPlugin("FAKE_HOOK", transport=Rec((500, "boom")))
    with pytest.raises(WebhookError) as e:
        p.send({}, "x")
    assert "hooks.example" not in str(e.value)
    with pytest.raises(NotImplementedError):
        p.read({})
    monkeypatch.setenv("FAKE_HOOK", "http://insecure.invalid/x")
    with pytest.raises(WebhookError):
        p.verify()


def test_discovery_finds_plugins_without_core_edit():
    reg = discover(use_entry_points=False)
    subs = [p.subtype for p in reg.plugins("communication")]
    assert "slack" in subs and "webhook" in subs
    for s in ("slack", "webhook"):
        info = reg.plugin("communication", s)
        assert info.skill_path and info.skill_path.read_text().strip()
    assert reg.category("communication").skill_path.read_text().strip()
    assert not [e for e in reg.errors if "communication" in e]
