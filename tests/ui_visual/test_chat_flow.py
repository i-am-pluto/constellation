"""Chat page in a real browser against a fake chat API and fake SSE (route interception), so it does not need the
backend. Dev only (Playwright). Set CHAT_SHOTS=<dir> to also save screenshots."""

import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")
pytestmark = pytest.mark.dev_ui

VIEWPORT = {"width": 1366, "height": 768}
APP = "application:sample-app"
GRAPH = {"nodes": [{"id": APP, "type": "application", "name": "sample-app", "confidence": 0.9, "provenance": "scanner"},
                   {"id": "party:team-pay", "type": "party", "name": "team-pay", "confidence": 0.5, "provenance": "model"}],
         "edges": [{"id": "e1", "source": APP, "target": "party:team-pay", "type": "owned_by", "confidence": 0.5}]}
PROPOSED = {"kind": "edge", "spec": {"type": "owned_by", "src": APP, "dst": "party:team-pay"}, "reason": "CODEOWNERS lists team-pay"}


class Fake:
    def __init__(self, events=None, status="idle"):
        self.events, self.status, self.posts, self.answers = list(events or []), status, [], []
        self.lock = threading.Lock()

    def add(self, type_, payload):
        with self.lock:
            self.events.append({"seq": len(self.events) + 1, "type": type_, "payload": payload})

    def sse(self, after):
        with self.lock:
            evs = [e for e in self.events if e["seq"] > after]
        return "retry: 300\n\n" + "".join(f"id: {e['seq']}\nevent: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in evs)


def seeded() -> Fake:
    f = Fake()
    f.add("user_message", {"text": "scan /repos/sample-app"})
    f.add("turn", {"state": "start", "n": 1})
    f.add("tool", {"name": "start_scan", "summary": "Started a scan of sample-app"})
    f.add("message", {"role": "agent", "text": "Started the scan. Progress is at /jobs/job-1234."})
    f.add("tool", {"name": "graph_query", "summary": "Read 12 nodes"})
    f.add("message", {"role": "agent", "text": "I think team-pay owns this service."})
    f.add("question", {"question_id": "q1", "kind": "confirm_fact", "text": "Is team-pay the owner of sample-app?",
                       "proposed": PROPOSED, "target_id": "party:team-pay"})
    f.add("message", {"role": "agent", "text": "", "focus": "party:team-pay"})
    f.add("turn", {"state": "end", "n": 1})
    return f


def _fulfill_json(route, data, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(data))


def wire(page, fake: Fake):
    view = lambda: {"id": "c1", "title": "Scan sample-app", "status": fake.status, "application_id": APP,
                    "subject_id": APP, "open_questions": []}

    def chat(route):
        req, url = route.request, route.request.url
        path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
        if path == "/api/chat" and req.method == "GET":
            return _fulfill_json(route, [{"id": "c1", "title": "Scan sample-app", "application_id": APP, "status": fake.status,
                                          "updated_at": "2026-01-01T00:00:00Z", "last_message": "I think team-pay owns this service."}])
        if path == "/api/chat" and req.method == "POST":
            return _fulfill_json(route, {"id": "c1", "status": "idle", "title": "New chat"}, 201)
        if path == "/api/chat/c1":
            return _fulfill_json(route, view())
        if path == "/api/chat/c1/messages":
            body = req.post_data_json
            fake.posts.append(body["text"])
            if fake.status == "running":
                return _fulfill_json(route, {"error": {"code": "turn_in_progress", "message": "busy"}}, 409)
            fake.add("user_message", {"text": body["text"]})
            fake.add("turn", {"state": "start", "n": 2})
            return _fulfill_json(route, {"turn": 2}, 202)
        route.fallback()

    def events(route):
        after = int(route.request.headers.get("last-event-id") or 0)
        route.fulfill(status=200, content_type="text/event-stream", body=fake.sse(after))

    def answer(route):
        body = route.request.post_data_json
        fake.answers.append(body)
        fake.add("answer", {"question_id": body["question_id"], "action": body["action"], "value": body.get("value")})
        _fulfill_json(route, {"ok": True})

    page.route(re.compile(r".*/api/chat(/.*)?(\?.*)?$"), chat)
    page.route(re.compile(r".*/api/sessions/c1/events.*"), events)
    page.route(re.compile(r".*/api/sessions/c1/answer$"), answer)
    page.route(re.compile(r".*/api/graph.*"), lambda r: _fulfill_json(r, GRAPH))


@pytest.fixture(scope="module")
def base():
    import uvicorn

    os.environ.pop("DATABASE_URL", None)
    from constellation.api.app import create_app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture()
def browser_page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport=VIEWPORT)
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        yield page
        b.close()


def shot(page, name):
    d = os.environ.get("CHAT_SHOTS")
    if d:
        Path(d).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(d) / f"chat-{name}.png"))


def test_empty_state_and_chips(base, browser_page):
    page = browser_page
    wire(page, Fake())
    page.goto(f"{base}/chat", wait_until="load")
    assert page.locator("#st-empty").is_visible()
    page.wait_for_selector(".ch-item")
    page.click("text=Show gaps")
    assert page.input_value("#msg") == "Show gaps in this application"
    shot(page, "empty")
    assert not page.errors, page.errors


def test_reload_restores_transcript_cards_and_focus(base, browser_page):
    page = browser_page
    fake = seeded()
    wire(page, fake)
    page.goto(f"{base}/chat?chat=c1", wait_until="load")
    page.wait_for_selector(".ch-q button:has-text('Accept')")
    assert page.locator(".ch-user").inner_text() == "scan /repos/sample-app"
    assert page.locator(".ch-agent").count() == 2
    assert page.locator(".ch-tool").count() == 2
    assert page.locator(".ch-agent a[href='/jobs/job-1234']").count() == 1
    summary = page.locator(".ch-prop").inner_text()
    assert "owned_by" in summary and "party:team-pay" in summary and "CODEOWNERS" in summary
    assert page.locator("#msg").is_enabled() and page.locator("#working").is_hidden()
    page.wait_for_function("window.chatPane && chatPane.cy.nodes().length === 2", timeout=15000)
    shot(page, "transcript")
    # Accept goes to the sessions answer endpoint and the card locks when the answer event arrives
    page.click(".ch-q button:has-text('Accept')")
    page.wait_for_selector(".ch-result:has-text('Accepted')")
    assert fake.answers[0]["question_id"] == "q1" and fake.answers[0]["action"] == "accept"
    assert page.locator(".ch-q").get_attribute("data-done") == "1"
    assert not page.errors, page.errors


def test_send_disables_box_while_turn_runs(base, browser_page):
    page = browser_page
    fake = seeded()
    wire(page, fake)
    page.goto(f"{base}/chat?chat=c1", wait_until="load")
    page.wait_for_selector(".ch-q")
    page.fill("#msg", "line one")
    page.press("#msg", "Shift+Enter")
    assert "\n" in page.input_value("#msg") and not fake.posts
    page.fill("#msg", "show gaps")
    page.press("#msg", "Enter")
    page.wait_for_selector(".ch-user:has-text('show gaps')")
    assert fake.posts == ["show gaps"]
    assert page.locator("#msg").is_disabled() and page.locator("#working").is_visible()
    shot(page, "working")
    fake.add("message", {"role": "agent", "text": "No model access: set ANTHROPIC_API_KEY to enable the agent."})
    fake.add("turn", {"state": "end", "n": 2})
    page.wait_for_selector("#banner:not([hidden])")
    assert "No model access" in page.inner_text("#banner")
    page.wait_for_function("!document.getElementById('msg').disabled")
    shot(page, "no-access")
    assert not page.errors, page.errors


def test_error_state_when_chat_missing(base, browser_page):
    page = browser_page
    wire(page, Fake())
    page.route(re.compile(r".*/api/chat/nope$"), lambda r: _fulfill_json(r, {"error": {"code": "chat_not_found", "message": "gone"}}, 404))
    page.goto(f"{base}/chat?chat=nope", wait_until="load")
    page.wait_for_selector("#st-error:not([hidden])")
    assert "Could not open the chat" in page.inner_text("#st-error")
