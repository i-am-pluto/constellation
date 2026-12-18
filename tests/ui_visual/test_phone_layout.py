"""Every page fits a phone screen: nothing makes the page wider than the viewport (which zooms the whole page out)."""

import pytest

PAGES = ["/chat", "/graph", "/apps", "/vendors", "/board", "/jobs"]


@pytest.mark.parametrize("path", PAGES)
def test_page_is_no_wider_than_a_phone(live, ui_page, path):
    ui_page.set_viewport_size({"width": 390, "height": 844})
    ui_page.goto(live.url + path, wait_until="networkidle")
    width, viewport = ui_page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
    assert width <= viewport, f"{path} is {width}px wide on a {viewport}px screen"
