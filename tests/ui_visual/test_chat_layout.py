"""The chat-first layout in a real browser."""

from __future__ import annotations

import pytest

from constellation.graph.model.models import Node, NodeType

pytestmark = pytest.mark.dev_ui
USER = "user:test"
APP = "application:pay"


def seed(live):
    live.graph.upsert_node(Node(id=APP, type=NodeType.APPLICATION, name="pay", confidence=1.0, source=USER),
                           actor=USER)


def send(page, text):
    page.locator("#msg").fill(text)
    page.locator("#send").click()


def test_graph_stays_out_of_the_way_and_steps_fold_into_one_line(live, ui_page):
    seed(live)
    live.runtime.scripts.append([("tool", "search_graph", {"query": "pay"}), ("tool", "search_graph", {"query": "p"}),
                                 ("delta", "One app: pay.")])
    page = ui_page
    page.goto(f"{live.url}/chat")
    assert page.locator(".ch-graph").is_hidden()
    send(page, "what apps are there?")
    page.locator(".ch-agent", has_text="One app").wait_for()
    steps = page.locator(".ch-steps")
    assert steps.count() == 1 and "Looked at 2 things" in steps.locator("summary").inner_text()
    assert page.locator(".ch-list .ch-item .t", has_text="what apps are there?").count() == 1
    assert page.locator(".ch-graph").is_hidden() and page.errors == []


def test_stop_button_ends_a_long_reply(live, ui_page):
    live.runtime.scripts.append([("delta", "Working on it."), ("sleep", 60)])
    page = ui_page
    page.goto(f"{live.url}/chat")
    send(page, "take your time")
    page.get_by_role("button", name="Stop").click()
    page.locator(".ch-note", has_text="Stopped").wait_for()
    page.wait_for_function("!document.getElementById('msg').disabled")
    assert page.locator(".ch-agent").count() == 1 and page.get_by_role("button", name="Stop").is_hidden()


def test_cards_use_names_and_a_connection_is_added_from_chat(live, ui_page):
    seed(live)
    live.runtime.scripts.append([
        ("tool", "propose_graph_change", {"kind": "node", "reason": "r", "spec": {
            "id": "party:ops", "type": "party", "name": "ops", "props": {"kind": "team"}}}),
        ("tool", "propose_connection", {"catalog_id": "docker-logs", "reason": "no logs yet"}),
        ("delta", "Two things to accept."),
    ])
    page = ui_page
    page.goto(f"{live.url}/chat")
    send(page, "set up logs")
    card = page.locator(".ch-proposal", has_text="docker-logs")
    card.get_by_role("button", name="Accept").click()
    card.get_by_text("Applied").wait_for()
    assert "party:ops" not in page.locator(".ch-proposal").first.inner_text()


def test_ask_about_an_app(live, ui_page):
    seed(live)
    page = ui_page
    page.goto(f"{live.url}/apps")
    page.get_by_role("link", name="Ask about this").first.click()
    page.wait_for_function("location.search.startsWith('?chat=')")
    page.wait_for_function("document.getElementById('msg').value === 'Tell me about pay.'")
    page.locator(".ch-graph").wait_for()


def test_phone_keeps_the_composer_on_screen(live, ui_page):
    live.runtime.scripts.append([("delta", "line\n\n" * 60)])
    page = ui_page
    page.set_viewport_size({"width": 390, "height": 700})
    page.goto(f"{live.url}/chat")
    send(page, "long one")
    page.locator(".ch-agent").wait_for()
    box = page.locator("#composer").bounding_box()
    assert box["y"] + box["height"] <= 700
    item = page.locator(".ch-item").first
    assert not item.is_visible()
    page.get_by_role("button", name="Chats").click()
    item.wait_for(state="visible")
    item.click()
    item.wait_for(state="hidden")
    assert page.errors == []
