import json
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from constellation.connectors.plugins.cost_observability.superset.plugin import SupersetCost
from constellation.connectors.registry import discover

FX = Path(__file__).parent / "fixtures" / "real"
S, U = date(2026, 11, 1), date(2026, 12, 1)


def fx(name):
    return json.loads((FX / f"{name}.json").read_text())


def make(monkeypatch, routes, seen, csrf_status=200):
    monkeypatch.setenv("FAKE_SUPERSET", "https://superset.example.test/")

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/api/v1/security/csrf_token/":
            return httpx.Response(csrf_status, json=fx("csrf")["response"] if csrf_status == 200 else {"msg": "no"})
        if req.url.path == "/api/v1/chart/data":
            return httpx.Response(200, json=routes(json.loads(req.content)))
        return httpx.Response(404)

    return SupersetCost("FAKE_SUPERSET", client=httpx.Client(transport=httpx.MockTransport(handler)))


def by_shape(body):
    q = body["queries"][0]
    if q["filters"][0]["val"] == ["no-such-app-zzz"]:
        return fx("empty")["response"]
    return fx("by_month" if "granularity" in q else "by_app")["response"]


@pytest.fixture
def seen():
    return []


@pytest.fixture
def plugin(monkeypatch, seen):
    return make(monkeypatch, by_shape, seen)


def test_by_app_parsing_and_request_shape(plugin, seen):
    out = plugin.cost({"app": ["datarails-usage-explorer", "datarails-cost-calculator"]}, S, U, "app")
    rec = fx("by_app")
    assert out["rows"] == [{"app": r["computed_app"], "amount": r["amount"]} for r in rec["response"]["result"][0]["data"]]
    assert out["total"] == pytest.approx(sum(r["amount"] for r in out["rows"])) and out["unit"] == "amount"
    assert out["since"] == "2026-11-01" and out["until"] == "2026-12-01"
    csrf, post = seen
    assert csrf.method == "GET"
    assert post.headers["x-csrftoken"] == "FAKE-CSRF-TOKEN" and post.headers["referer"] == "https://superset.example.test/"
    assert json.loads(post.content) == rec["request"]["body"]


def test_by_month(plugin):
    out = plugin.cost({"app": ["datarails-usage-explorer", "datarails-cost-calculator"]}, datetime(2026, 11, 1), datetime(2026, 12, 1), "month")
    assert out["rows"] == [{"month": "2026-11", "amount": fx("by_month")["response"]["result"][0]["data"][0]["amount"]}]


def test_group_by_variants_build_columns(monkeypatch, seen):
    p = make(monkeypatch, lambda b: {"result": [{"data": [{"computed_cell": "c", "computed_pod": "p", "amount": 1.5}], "error": None}]}, seen)
    out = p.cost({"cell": "c", "exclude_distribution": True}, S, U, "cell,pod")
    assert out["rows"] == [{"cell": "c", "pod": "p", "amount": 1.5}]
    q = json.loads(seen[-1].content)["queries"][0]
    assert q["columns"] == ["computed_cell", "computed_pod"]
    assert {"col": "from_distribution", "op": "==", "val": "false"} in q["filters"]
    p.cost({}, S, U)  # no grouping: single total row
    assert json.loads(seen[-1].content)["queries"][0]["columns"] == []


def test_empty_result(plugin):
    out = plugin.cost({"app": "no-such-app-zzz"}, S, U, "app")
    assert out["rows"] == [] and out["total"] == 0


def test_csrf_failure_message(monkeypatch, seen):
    p = make(monkeypatch, by_shape, seen, csrf_status=403)
    with pytest.raises(RuntimeError, match="CSRF token fetch failed"):
        p.cost({}, S, U, "app")
    assert p.verify()["ok"] is False and "CSRF" in p.verify()["detail"]


def test_verify_ok(plugin):
    assert plugin.verify()["ok"] is True


def test_verify_fails_without_env(monkeypatch):
    monkeypatch.delenv("FAKE_SUPERSET", raising=False)
    assert SupersetCost("FAKE_SUPERSET").verify()["ok"] is False


def test_date_rules(plugin):
    with pytest.raises(ValueError):
        plugin.cost({}, date(2026, 11, 15), U)
    with pytest.raises(ValueError):
        plugin.cost({}, U, S)
    with pytest.raises(ValueError):
        plugin.cost({}, S, U, "bogus")
    with pytest.raises(ValueError):
        plugin.cost({})


def test_raw_query_and_metrics(plugin, seen):
    rec = fx("by_month")
    assert plugin.raw_query(rec["request"]["body"]) == rec["response"]
    assert json.loads(seen[-1].content) == rec["request"]["body"]
    assert plugin.metrics({})["unit"] == "amount"


def test_discovery_lists_plugin_without_core_edit():
    reg = discover(use_entry_points=False)
    assert ("cost_observability", "superset") in [(p.category, p.subtype) for p in reg.plugins()]
    info = reg.plugin("cost_observability", "superset")
    assert info.skill_path is not None and info.scripts_dir is not None
    assert not [e for e in reg.errors if "superset" in e]
