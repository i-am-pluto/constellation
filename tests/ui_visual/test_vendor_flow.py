"""Vendors page in a real browser: add a plugin vendor from a local directory, see its tools, test a read tool."""

from __future__ import annotations

import pytest

from tests.vendors.conftest import echo_stdio, make_plugin

pytestmark = pytest.mark.dev_ui


def test_vendor_add_inspect_test_flow(live, ui_page, tmp_path):
    plugin = make_plugin(tmp_path / "notes-plugin", mcp={"echo": echo_stdio()})
    page = ui_page
    page.goto(f"{live.url}/vendors")
    page.get_by_text("Nothing connected yet").wait_for()
    page.locator("#vendor-source").fill(str(plugin))
    page.locator("#vendor-kind").select_option("plugin")
    page.locator("#vendor-categories").fill("docs")
    page.get_by_role("button", name="Add connection").click()

    page.wait_for_url(f"{live.url}/vendors/notes")
    tools = page.locator(".vd-tools")
    tools.get_by_role("cell", name="shout", exact=True).wait_for()
    rows = {cells[1]: cells for cells in (row.split("\t") for row in tools.locator("tbody tr").all_inner_texts())}
    assert rows["echo"][0] == "echo" and rows["shout"][0] == "echo"  # server, tool
    access = tools.locator("select")
    assert access.nth(0).input_value() == "read" and access.nth(1).input_value() == "write"
    assert page.locator(".vd-skills").get_by_text("notes-docs").is_visible()

    page.locator("#test-args").fill('{"text": "hello from the browser"}')
    page.get_by_role("button", name="Test a read tool").click()
    page.locator("#test-result").get_by_text("hello from the browser").wait_for()

    page.goto(f"{live.url}/vendors")
    page.locator(".vd-list").get_by_role("link", name="notes").wait_for()
    assert page.errors == []
