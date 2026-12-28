"""webhook tools: JSON POSTs to the https URL in WEBHOOK_URL (write tools)."""

from __future__ import annotations

import json

import pytest

from constellation.integrations.vendors.local_server import webhook
from constellation.integrations.vendors.local_server.exceptions import WebhookError


class Recorder:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def url(monkeypatch):
    monkeypatch.setenv("WEBHOOK_URL", "https://hooks.example.invalid/T000/secret")


def test_send_and_post(monkeypatch):
    rec = Recorder((200, "ok"), (200, {"done": 1}))
    monkeypatch.setattr(webhook, "post_json", rec)
    assert webhook.check() == {"ok": True} and rec.calls == []  # checking never posts
    assert webhook.send("hello", thread="t1", payload={"channel": "ops"}) == {"status": 200, "response": "ok"}
    assert json.loads(rec.calls[0][2]) == {"channel": "ops", "text": "hello", "thread": "t1"}
    assert webhook.post({"blocks": []})["response"] == {"done": 1}


def test_errors_hide_the_url(monkeypatch):
    monkeypatch.setattr(webhook, "post_json", Recorder((500, "boom")))
    with pytest.raises(WebhookError) as caught:
        webhook.send("x")
    assert "hooks.example" not in str(caught.value)
    monkeypatch.setenv("WEBHOOK_URL", "http://insecure.invalid/x")
    with pytest.raises(WebhookError):
        webhook.check()
