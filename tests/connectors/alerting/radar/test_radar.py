import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from constellation.connectors.base import SubtypePlugin
from constellation.connectors.categories.alerting.interface import Alerting
from constellation.connectors.plugins.alerting.radar.plugin import (
    NotSupported, RadarError, RadarPlugin, RadarTicketError, TICKET_MESSAGE,
)
from constellation.connectors.registry import discover

REAL = (Path(__file__).parent / "fixtures" / "real" / "search_datarails_nocode_api_7d.json").read_text()
SCOPE = {"app": "datarails-nocode-api"}
MARK = "\n__HTTP_STATUS__"


class Runner:
    """Replays a recorded body; answers klist -s and the curl call."""

    def __init__(self, body=REAL, status="200", rc=0, ticket=True):
        self.body, self.status, self.rc, self.ticket, self.calls = body, status, rc, ticket, []

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[0] == "klist":
            return (0 if self.ticket else 1), "", ""
        return self.rc, self.body + MARK + self.status, ""

    def curl(self):
        return [c for c in self.calls if c[0] == "curl"][0]


def make(**kw):
    r = Runner(**kw)
    return RadarPlugin("RADAR_URL", runner=r, env={}), r


def test_is_plugin_and_alerting():
    assert issubclass(RadarPlugin, SubtypePlugin) and issubclass(RadarPlugin, Alerting)
    assert "auth" in RadarPlugin.config_schema()


def test_poll_parses_real_recording():
    p, r = make()
    out = p.poll(SCOPE, datetime(2026, 12, 10, tzinfo=timezone.utc))
    assert len(out) == 5
    a = out[0]
    assert (a["alert_source"], a["alert_id"], a["severity"], a["alarm_state"]) == ("datadog", "641725", "MEDIUM", "CLEARED")
    assert a["stability"] == "UAT" and a["app"] == "datarails-nocode-api" and a["pod"] is None
    assert a["generated_at"] == "2026-12-16T04:54:35Z" and a["resolved_at"] is None
    resolved = [x["resolved_at"] for x in out if x["resolved_at"]]
    assert resolved and all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", t) for t in resolved)  # nanos dropped
    assert not any("assign" in k for k in a)


def test_request_shape_is_safe_argv_list_with_negotiate():
    p, r = make()
    p.poll({**SCOPE, "pods": "uat-1, uat-2", "stabilities": ["uat"]}, datetime(2026, 12, 10, 8, 30, tzinfo=timezone.utc))
    argv = r.curl()
    assert isinstance(argv, list) and argv[:2] == ["curl", "-s"]
    assert "--negotiate" in argv and argv[argv.index("-u") + 1] == ":"
    assert "https://radar.ia55.net/api/alert/search" in argv
    assert argv[argv.index("-m") + 1] == "55"
    body = json.loads(argv[argv.index("-d") + 1])
    assert body["targetInfo"]["apps"] == ["datarails-nocode-api"]
    assert body["targetInfo"]["pods"] == ["uat-1", "uat-2"] and body["targetInfo"]["stabilities"] == ["uat"]
    assert body["onCallGroups"] == ["DATARAILS"] and body["startDateGenerated"] == "2026-12-10 08:30:00"
    assert not any("Authorization" in str(x) for x in argv)


def test_base_url_from_env_ref():
    r = Runner()
    RadarPlugin("R", runner=r, env={"R": "https://radar.example.invalid/"}).poll(SCOPE)
    assert "https://radar.example.invalid/api/alert/search" in r.curl()


def test_control_bytes_stripped():
    dirty = REAL.replace('"alertSummary": "High', '"alertSummary": "\x01\x02High\x1f', 1)
    with pytest.raises(ValueError):
        json.loads(dirty)  # proves the fixture would break plain json
    p, _ = make(body=dirty)
    out = p.poll(SCOPE)
    assert out[0]["summary"].startswith("High memory usage") and len(out) == 5


def test_empty_results():
    p, _ = make(body=json.dumps({"success": True, "results": []}))
    assert p.poll(SCOPE) == []
    p, _ = make(body=json.dumps({"success": True, "results": None}))
    assert p.poll(SCOPE) == []


def test_success_false_raises():
    p, _ = make(body=json.dumps({"success": False, "statusMessage": "bad query"}))
    with pytest.raises(RadarError, match="bad query"):
        p.poll(SCOPE)


@pytest.mark.parametrize("app", ["", "Bad App", "x;rm -rf", "a", "../x", None])
def test_unsafe_app_rejected_before_any_call(app):
    p, r = make()
    with pytest.raises(ValueError):
        p.poll({"app": app})
    assert r.calls == []


def test_unsafe_pod_rejected():
    p, r = make()
    with pytest.raises(ValueError):
        p.poll({**SCOPE, "pods": ["ok", "bad pod"]})
    assert r.calls == []


def test_expired_ticket_via_klist():
    p, r = make(ticket=False)
    with pytest.raises(RadarTicketError, match="run kinit") as e:
        p.poll(SCOPE)
    assert str(e.value) == TICKET_MESSAGE == "radar needs a Kerberos ticket: run kinit"
    assert not [c for c in r.calls if c[0] == "curl"]
    assert p.verify() == {"ok": False, "detail": TICKET_MESSAGE}


def test_expired_ticket_via_401():
    p, _ = make(body="", status="401")
    with pytest.raises(RadarTicketError):
        p.poll(SCOPE)


def test_other_http_and_curl_failures():
    with pytest.raises(RadarError, match="HTTP 500"):
        make(body="oops", status="500")[0].poll(SCOPE)
    with pytest.raises(RadarError, match="rc=7"):
        make(body="", rc=7, status="000")[0].poll(SCOPE)
    with pytest.raises(RadarError, match="non-JSON"):
        make(body="<html>")[0].poll(SCOPE)


def test_verify_ok():
    assert make()[0].verify()["ok"] is True


def test_oncall_groups_only_and_routing_not_supported():
    p, _ = make()
    groups = p.oncall(SCOPE)
    assert groups == [{"on_call_group": "datarails", "on_call_sub_group": "squad1"}]
    with pytest.raises(NotSupported):
        p.routing(SCOPE)
    with pytest.raises(NotSupported):
        p.receive({})
    assert RadarPlugin.supports_receive is False


def test_raw_posts_any_body_and_scrubs():
    p, r = make(body=json.dumps({"success": True, "results": [], "note": "mail bob@other.example"}))
    out = p.raw({"anything": 1})
    assert json.loads(r.curl()[r.curl().index("-d") + 1]) == {"anything": 1}
    assert "other.example" not in out["note"]
    p.raw('{"as": "string"}')
    assert r.calls[-1][r.calls[-1].index("-d") + 1] == '{"as": "string"}'


def test_no_person_ids_in_surfaced_data():
    p, _ = make()
    assert "user1" not in json.dumps(p.poll(SCOPE)) + json.dumps(p.oncall(SCOPE))


def test_discovery_finds_plugin_without_core_edit():
    reg = discover(use_entry_points=False)
    info = reg.plugin("alerting", "radar")
    assert info.cls is RadarPlugin and info.skill_path and info.skill_path.is_file()
    assert "radar" in reg.category("alerting").plugins
    assert not [e for e in reg.errors if "alerting" in e]
    assert reg.category("alerting").skill_path.read_text().strip()
