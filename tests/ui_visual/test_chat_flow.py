"""Chat page in a real browser against the real app and a scripted harness: the reply streams in, a proposal card
is accepted once, and a reload shows the same transcript with the card already decided."""

from __future__ import annotations

import pytest

from constellation.graph.model.models import Node, NodeType

pytestmark = pytest.mark.dev_ui
USER = "user:test"
APP = "application:pay"
SPEC = {"id": "party:payments", "type": "party", "name": "payments", "props": {"kind": "team"}}


def send(page, text):
    page.locator("#msg").fill(text)
    page.locator("#send").click()


def test_chat_streams_and_proposal_accept(live, ui_page):
    live.graph.upsert_node(Node(id=APP, type=NodeType.APPLICATION, name="pay", confidence=1.0, source=USER),
                           actor=USER)
    live.runtime.scripts.append([
        ("delta", "Reading the README. "),
        ("tool", "propose_graph_change", {"kind": "node", "spec": SPEC, "reason": "README names the payments team"}),
        ("delta", "I proposed the payments team as a node."),
    ])
    page = ui_page
    page.goto(f"{live.url}/chat")
    send(page, "who owns pay?")
    page.locator(".ch-agent", has_text="I proposed the payments team").wait_for()
    card = page.locator(".ch-proposal")
    card.get_by_text("README names the payments team").wait_for()
    assert card.count() == 1
    card.get_by_role("button", name="Accept").click()
    card.get_by_text("Applied").wait_for()
    node = live.graph.get_node("party:payments")
    assert node.locked and node.source == "user:local"
    assert card.get_by_role("button", name="Accept").is_disabled()

    page.reload()
    page.locator(".ch-agent", has_text="I proposed the payments team").wait_for()
    page.locator(".ch-proposal").get_by_text("Applied").wait_for()
    assert page.locator(".ch-user").count() == 1 and page.locator(".ch-agent").count() == 1
    assert page.errors == []


def test_not_ready_harness_shows_the_fix(live, ui_page):
    live.runtime.ready = False
    try:
        page = ui_page
        page.goto(f"{live.url}/chat")
        send(page, "hello")
        page.locator(".ch-callout", has_text="run `claude` once").wait_for()
        page.wait_for_function("!document.getElementById('msg').disabled")
    finally:
        live.runtime.ready = True


def test_reply_renders_markdown_and_focus_opens_the_graph(live, ui_page):
    live.graph.upsert_node(Node(id=APP, type=NodeType.APPLICATION, name="pay", confidence=1.0, source=USER),
                           actor=USER)
    live.runtime.scripts.append([
        ("tool", "show_in_graph", {"node_ids": [APP]}),
        ("delta", "**pay** has:\n\n| field | value |\n|---|---|\n| owner | `payments` |\n\n"
                  "- one\n- two <script>window.pwned=1</script>\n"),
    ])
    page = ui_page
    page.goto(f"{live.url}/chat")
    page.get_by_role("button", name="New chat").click()  # a chat with no application yet
    send(page, "what do you know about pay?")
    reply = page.locator(".ch-agent").last
    reply.locator("strong", has_text="pay").wait_for()
    assert reply.locator("table td code", has_text="payments").count() == 1
    assert reply.locator("li").count() == 2 and "<script>" in reply.locator("li").last.inner_text()
    page.wait_for_function("window.chatPane && window.cy && window.cy.$(':selected').map(n => n.id()).includes('%s')" % APP)
    assert page.evaluate("window.pwned") is None and page.errors == []
