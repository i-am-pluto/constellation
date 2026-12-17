"""Find-and-fix-a-gap flow in a real browser on seeded data. Dev only (Playwright)."""

import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")
pytestmark = pytest.mark.dev_ui

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/ui"))
import shots  # noqa: E402


@pytest.fixture(scope="module")
def base():
    from seed import seed

    name = f"constellation_gapflow_{os.getpid()}"
    url = shots.db_url(shots.ADMIN_URL, name)
    shots.drop_db(name)
    import psycopg

    with psycopg.connect(shots.ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    proc, log = None, tempfile.NamedTemporaryFile("w+", suffix=".log")
    try:
        info = seed(url)
        port = shots.free_port()
        try:
            proc = shots.start_app(url, port, log)
        except RuntimeError:
            log.seek(0)
            raise RuntimeError(log.read()[-1500:])
        yield f"http://127.0.0.1:{port}", info["app_id"]
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(10)
        shots.drop_db(name)


def test_toggle_gaps_answer_and_node_turns_solid(base):
    from playwright.sync_api import sync_playwright

    url, app_id = base
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport=shots.VIEWPORT)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        t0 = time.time()
        page.goto(f"{url}/graph?root={app_id}&depth=2", wait_until="load")
        page.wait_for_function("window.cy && window.cy.nodes().length > 1")
        assert page.locator("#st-loading").is_hidden()
        page.check("#gaps-toggle")
        n_gaps = page.evaluate("cy.nodes('.gap').length")
        assert n_gaps >= 1
        assert page.inner_text("#gaps-title") == f"Gaps ({n_gaps})"
        page.screenshot(path=str(Path(tempfile.gettempdir()) / "t108-gaps.png"))

        # jump to a low-confidence connector node; its confirm question must show up
        page.click("#gaps-list li >> text=connector:")
        page.wait_for_selector("#qlist .q")
        target = page.inner_text("#f-id")
        assert target.startswith("connector:")
        assert page.evaluate("cy.getElementById(arguments[0]).hasClass('gap')".replace("arguments[0]", repr(target)))
        page.click("#qlist .q >> text=Accept")
        page.wait_for_function(
            "(id) => !cy.getElementById(id).hasClass('gap') && !cy.getElementById(id).data('low_confidence')", arg=target)
        assert page.locator("#gaps-title").inner_text() == f"Gaps ({n_gaps - 1})"
        elapsed = time.time() - t0
        print(f"gap flow took {elapsed:.1f}s")
        assert elapsed < 60 and not errors, errors
        b.close()


def test_focus_param_selects_node(base):
    from playwright.sync_api import sync_playwright

    url, app_id = base
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport=shots.VIEWPORT)
        page.goto(f"{url}/graph?root={app_id}&focus={app_id}", wait_until="load")
        page.wait_for_selector("#f-id")
        assert page.inner_text("#f-id") == app_id
        b.close()
