"""Radar alerting plugin (pull only): Kerberos-negotiated POST to the alert search endpoint.

Plugin Python = auth, transport and typed category methods. Auth is the caller's own Kerberos ticket
(``kinit``); this module never reads, prints or stores it. Transport is a ``curl --negotiate -u :``
subprocess run with an argument list (never a shell). ``raw(body)`` posts any search body.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, ClassVar

from pydantic import BaseModel

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.alerting.interface import Alerting
from constellation.connectors.scrub import scrub, scrub_obj

DEFAULT_BASE_URL = "https://radar.ia55.net"
SEARCH_PATH = "/api/alert/search"
TICKET_MESSAGE = "radar needs a Kerberos ticket: run kinit"
SAFE_APP = re.compile(r"[a-z0-9][a-z0-9._-]{1,80}")
SAFE_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # radar embeds raw control bytes in strings
_STATUS_MARK = "\n__HTTP_STATUS__"
DEFAULT_DAYS = 7
PAGE_SIZE = 200

# runner(argv) -> (returncode, stdout, stderr). Tests inject a replaying runner.
Runner = Callable[[list[str]], "tuple[int, str, str]"]


class RadarError(Exception):
    pass


class RadarTicketError(RadarError):
    """No usable Kerberos ticket."""

    def __init__(self) -> None:
        super().__init__(TICKET_MESSAGE)


class NotSupported(NotImplementedError):
    """Raised for optional category methods this tool does not implement."""


class RadarAlert(BaseModel):
    alert_source: str
    alert_id: str
    severity: str | None = None
    alarm_state: str | None = None
    current_state: str | None = None
    alert_class: str | None = None
    summary: str = ""
    app: str | None = None
    stability: str | None = None
    pod: str | None = None
    on_call_group: str | None = None
    on_call_sub_group: str | None = None
    generated_at: str | None = None
    resolved_at: str | None = None


def _subprocess_runner(argv: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(argv, capture_output=True, timeout=60, check=False)  # noqa: S603 - list argv, no shell
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def _ts(v: Any) -> str | None:
    """Radar serialises datetimes as [y, m, d, h, mi, s(, nanos)] (zone not stated; treated as UTC)."""
    if isinstance(v, list) and len(v) >= 3:
        y, mo, d, h, mi, sec = (list(v) + [0] * 6)[:6]
        return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:{sec:02d}Z"
    return v or None


def _alert(a: dict[str, Any]) -> RadarAlert:
    def s(key: str) -> str | None:
        v = a.get(key)
        return None if v is None or v == "" else str(v)

    return RadarAlert(
        alert_source=str(a.get("alertSource") or ""), alert_id=str(a.get("alertId")),
        severity=s("alertSeverity"), alarm_state=s("alarmState"), current_state=s("currentState"),
        alert_class=s("alertClass"), summary=scrub(str(a.get("alertSummary") or ""))[:200],
        app=s("alertTarget"), stability=s("targetStability"), pod=s("targetPod"),
        on_call_group=s("onCallGroup"), on_call_sub_group=s("onCallSubGroup"),
        generated_at=_ts(a.get("dateGenerated")), resolved_at=_ts(a.get("dateResolved")))


def _list(v: Any) -> list[str]:
    if v is None or v == "":
        return []
    items = v.split(",") if isinstance(v, str) else list(v)
    out = [str(i).strip() for i in items if str(i).strip()]
    for i in out:
        if not SAFE_TAG.fullmatch(i):
            raise ValueError(f"unsafe value {i!r}")
    return out


class RadarPlugin(SubtypePlugin, Alerting):
    category: ClassVar[str] = "alerting"
    subtype: ClassVar[str] = "radar"
    supports_receive: ClassVar[bool] = False

    @classmethod
    def config_schema(cls) -> dict[str, Any]:
        return {
            "endpoint_ref": f"NAME of an env var holding the Radar base URL (optional; default {DEFAULT_BASE_URL})",
            "auth": "caller's Kerberos ticket (kinit). In a container: KRB5CCNAME=FILE:<path> to a read-only mounted copy",
            "scope_keys": ["app", "pods", "stabilities"],
        }

    def __init__(self, endpoint_ref: str = "RADAR_URL", runner: Runner | None = None,
                 env: dict[str, str] | None = None, on_call_group: str = "DATARAILS") -> None:
        super().__init__(endpoint_ref)
        self._env = os.environ if env is None else env
        self._run = runner or _subprocess_runner
        self._group = on_call_group

    # -- transport -------------------------------------------------------------------------------
    def _url(self) -> str:
        return (self._env.get(self.endpoint_ref) or DEFAULT_BASE_URL).rstrip("/") + SEARCH_PATH

    def _has_ticket(self) -> bool:
        try:
            return self._run(["klist", "-s"])[0] == 0
        except (FileNotFoundError, subprocess.SubprocessError):
            return True  # no klist here; curl's own result decides

    def _post(self, body: Any) -> dict[str, Any]:
        if not self._has_ticket():
            raise RadarTicketError()
        data = body if isinstance(body, str) else json.dumps(body)
        argv = ["curl", "-s", "-m", "55", "--negotiate", "-u", ":", "-X", "POST", self._url(),
                "-H", "Content-Type: application/json", "-H", "accept: application/json",
                "-w", _STATUS_MARK + "%{http_code}", "-d", data]
        try:
            rc, out, _err = self._run(argv)
        except subprocess.TimeoutExpired as exc:
            raise RadarError("radar search timed out") from exc
        except FileNotFoundError as exc:
            raise RadarError("curl with GSS-Negotiate is not installed") from exc
        text, _, status = out.rpartition(_STATUS_MARK)
        if rc != 0:
            raise RadarError(f"radar search failed (curl rc={rc}); check network/VPN and run kinit if needed")
        if status.strip() == "401":
            raise RadarTicketError()
        if not status.strip().startswith("2"):
            raise RadarError(f"radar search -> HTTP {status.strip() or '?'}")
        try:
            doc = json.loads(_CONTROL.sub("", text))
        except ValueError as exc:
            raise RadarError("radar returned a non-JSON response") from exc
        if not isinstance(doc, dict):
            raise RadarError("radar returned an unexpected response shape")
        if not doc.get("success", True):
            raise RadarError(f"radar: {scrub(str(doc.get('statusMessage')))[:100]}")
        return doc

    # -- plugin API ------------------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        """Check that a Kerberos ticket is present. No network call. Never raises."""
        if self._has_ticket():
            return {"ok": True, "detail": "kerberos ticket present"}
        return {"ok": False, "detail": TICKET_MESSAGE}

    def raw(self, body: Any) -> dict[str, Any]:
        """Full-capability call: POST any body (dict or JSON string) to the alert search endpoint."""
        return scrub_obj(self._post(body))

    @staticmethod
    def _body(app: str, pods: list[str], stabilities: list[str], start: datetime, end: datetime,
              group: str) -> dict[str, Any]:
        empty: dict[str, list[str]] = {"apps": [], "pods": [], "stabilities": [], "clients": [], "hosts": [],
                                       "runtimeUsers": []}
        fmt = "%Y-%m-%d %H:%M:%S"
        return {"sourceInfo": dict(empty),
                "targetInfo": {**empty, "apps": [app], "pods": pods, "stabilities": stabilities},
                "assignees": None, "escalations": None, "onCallGroups": [group], "onCallSubGroups": None,
                "alertKeys": None, "pageSize": PAGE_SIZE, "alarmStates": None, "alertStates": [],
                "alertClasses": None, "severities": None, "pageNumber": 1,
                "startDateGenerated": start.strftime(fmt), "endDateGenerated": end.strftime(fmt)}

    def _search(self, scope: Scope, since: datetime | None) -> list[RadarAlert]:
        app = str(scope.get("app") or "")
        if not SAFE_APP.fullmatch(app):
            raise ValueError("unsafe or missing app name in scope['app']")
        pods, stabs = _list(scope.get("pods")), _list(scope.get("stabilities"))
        now = datetime.now(timezone.utc)
        if since is None:
            since = now - timedelta(days=DEFAULT_DAYS)
        elif since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        body = self._body(app, pods, stabs, since.astimezone(timezone.utc), now, self._group)
        doc = self._post(body)
        rows = [a for a in (doc.get("results") or []) if isinstance(a, dict) and a.get("alertId") is not None]
        return [_alert(a) for a in rows[:PAGE_SIZE]]

    # -- Alerting --------------------------------------------------------------------------------
    def poll(self, scope: Scope, since: datetime | None = None) -> list[dict[str, Any]]:
        return [a.model_dump() for a in self._search(scope, since)]

    def oncall(self, scope: Scope) -> list[dict[str, Any]]:
        """Distinct on-call group/sub-group seen on the app's recent alerts. Radar's search returns no
        roster, and person ids on alerts are deliberately not surfaced."""
        seen: dict[tuple[str | None, str | None], dict[str, Any]] = {}
        for a in self._search(scope, None):
            seen.setdefault((a.on_call_group, a.on_call_sub_group),
                            {"on_call_group": a.on_call_group, "on_call_sub_group": a.on_call_sub_group})
        return list(seen.values())

    def routing(self, scope: Scope) -> dict[str, Any]:
        raise NotSupported("no routing endpoint is recorded; alerts only carry onCallGroup/onCallSubGroup (see oncall)")

    def receive(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotSupported("radar has no webhook; use poll()")
