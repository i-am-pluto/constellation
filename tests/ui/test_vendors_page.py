"""Vendors page shells: the list and one vendor's page; vendors.js fills them from /api/vendors."""

from fastapi.testclient import TestClient

from constellation.api.app import create_app


def test_vendors_list_page_has_catalog_and_add_form():
    html = TestClient(create_app()).get("/vendors").text
    assert '<a href="/vendors" class="active">Connections</a>' in html
    for needle in ('id="catalog"', 'id="vendor-source"', 'id="vendor-kind"', 'id="vendor-categories"',
                   "Add connection", "/static/vendors/vendors.js", "state-loading", "state-empty", "state-error"):
        assert needle in html, needle


def test_vendor_page_carries_the_id_and_sections():
    html = TestClient(create_app()).get("/vendors/notion").text
    assert 'data-vendor="notion"' in html
    for needle in ("vd-tools", "vd-skills", 'id="vd-login"', 'id="test-args"', "Test a read tool"):
        assert needle in html, needle


def test_vendor_page_rejects_odd_ids():
    assert TestClient(create_app()).get("/vendors/..%2Fetc").status_code == 404
    assert TestClient(create_app()).get("/vendors/Bad%20Id").status_code == 404


def test_vendors_script_uses_the_api_and_no_inner_html():
    from pathlib import Path

    from constellation.integrations.vendors import pages as vendor_pages

    js = (Path(__file__).resolve().parents[2] / "constellation/ui/web/static/vendors/vendors.js").read_text()
    for needle in ("/api/vendors", "/inspect", "/update", "/login", "/token", "/test", "tool_access"):
        assert needle in js, needle
    assert "innerHTML" not in js
