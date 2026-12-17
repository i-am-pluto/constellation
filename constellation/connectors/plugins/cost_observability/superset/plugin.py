"""Superset cost plugin: anonymous read with CSRF, typed cost() over dataset ``cost_ownership_report``.

Endpoint: env var named by ``endpoint_ref`` holds the base URL. No token or credential exists: the
instance allows anonymous read; a session CSRF token is fetched (cookie jar kept) and sent on POSTs.
The transport is an injectable ``httpx.Client`` so tests replay recorded responses.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from typing import Any, ClassVar

import httpx

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.cost_observability.interface import CostObservability

CSRF_PATH = "/api/v1/security/csrf_token/"
DATA_PATH = "/api/v1/chart/data"
DATASOURCE = {"id": 1, "type": "table"}
UNIT = "amount"  # the dataset does not say a currency; never claim USD

# group_by name -> dataset column
DIMENSIONS = {"app": "computed_app", "pod": "computed_pod", "cell": "computed_cell", "class": "computed_cost_class",
              "service": "computed_service", "owner": "computed_owner", "dist": "from_distribution",
              "month": "metered_date"}
_SCOPE_FILTERS = {"app": "computed_app", "pod": "computed_pod", "cell": "computed_cell", "cost_class": "computed_cost_class"}


class SupersetCost(SubtypePlugin, CostObservability):
    category: ClassVar[str] = "cost_observability"
    subtype: ClassVar[str] = "superset"

    config_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "required": ["endpoint_ref"],
        "properties": {
            "endpoint_ref": {"type": "string", "description": "Env var NAME holding the Superset base URL (anonymous read, no token)"},
        },
        "scope_schema": {
            "app": "application name or list of names (computed_app)",
            "pod": "tenant/pod (computed_pod)", "cell": "cluster/cell (computed_cell)",
            "cost_class": "cost class, e.g. saas (computed_cost_class)",
            "exclude_distribution": "true to drop shared cost distributed onto rows (from_distribution != 'false')",
        },
    }

    def __init__(self, endpoint_ref: str, client: httpx.Client | None = None, timeout: float = 120.0) -> None:
        super().__init__(endpoint_ref)
        self._client = client or httpx.Client(timeout=timeout)
        self._csrf: str | None = None

    # -- transport ---------------------------------------------------------------------------
    def _base_url(self) -> str:
        url = os.environ.get(self.endpoint_ref, "")
        if not url:
            raise RuntimeError(f"env var {self.endpoint_ref} is not set")
        return url.rstrip("/")

    def _csrf_token(self) -> str:
        if self._csrf:
            return self._csrf
        try:
            resp = self._client.get(self._base_url() + CSRF_PATH, headers={"Accept": "application/json"})
            token = resp.json().get("result") if resp.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise RuntimeError(f"Superset CSRF token fetch failed: {type(exc).__name__}") from exc
        if not token:
            raise RuntimeError(f"Superset CSRF token fetch failed: HTTP {resp.status_code} without a result token")
        self._csrf = str(token)
        return self._csrf

    def _post_chart_data(self, body: dict[str, Any]) -> dict[str, Any]:
        base = self._base_url()
        headers = {"X-CSRFToken": self._csrf_token(), "Referer": base + "/", "Accept": "application/json"}
        resp = self._client.post(base + DATA_PATH, headers=headers, json=body)
        if resp.status_code >= 400:
            raise RuntimeError(f"Superset chart/data failed: HTTP {resp.status_code}")
        return resp.json()

    # -- plugin API --------------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        """Cheap reachability check (CSRF fetch). Never raises; returns {ok, detail}."""
        try:
            self._csrf = None
            self._csrf_token()
            return {"ok": True, "detail": "reachable, anonymous session with CSRF token"}
        except Exception as exc:
            return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}

    def cost(self, scope: Scope, since: datetime | date | None = None, until: datetime | date | None = None,
             group_by: str | None = None) -> dict[str, Any]:
        """Sum of ``amount`` per group. ``since``/``until`` are first-of-month dates, ``until`` exclusive.
        group_by: comma list of app,pod,cell,class,service,owner,dist,month."""
        if since is None or until is None:
            raise ValueError("since and until (first-of-month dates, until exclusive) are required")
        s, u = _month_start(since, "since"), _month_start(until, "until")
        if not s < u:
            raise ValueError("since must be before until")
        keys = [k.strip() for k in group_by.split(",")] if group_by else []
        bad = [k for k in keys if k not in DIMENSIONS]
        if bad:
            raise ValueError(f"unknown group_by {bad}; choose from {sorted(DIMENSIONS)}")
        cols = [DIMENSIONS[k] for k in keys if k != "month"] + (["metered_date"] if "month" in keys else [])
        filters = _filters(scope) + [{"col": "metered_date", "op": "TEMPORAL_RANGE", "val": f"{s} : {u}"}]
        q: dict[str, Any] = {"columns": cols, "metrics": [{"expressionType": "SQL", "sqlExpression": "SUM(amount)", "label": "amount"}],
                             "filters": filters, "orderby": [["amount", False]], "row_limit": 10000}
        if "month" in keys:
            q.update(extras={"time_grain_sqla": "P1M"}, granularity="metered_date", orderby=[["metered_date", True]])
        raw = self._post_chart_data({"datasource": DATASOURCE, "queries": [q], "result_format": "json", "result_type": "full"})
        rows = []
        for r in _data(raw):
            row = {k: _fmt(k, r[DIMENSIONS[k]]) for k in keys}
            row["amount"] = float(r["amount"])
            rows.append(row)
        return {"rows": rows, "total": sum(r["amount"] for r in rows), "unit": UNIT, "group_by": keys,
                "since": str(s), "until": str(u)}

    def metrics(self, scope: Scope, **params: Any) -> dict[str, Any]:
        """What the source can report: the dataset, its summable metric and groupable columns."""
        return {"dataset": "cost_ownership_report", "datasource_id": DATASOURCE["id"], "metric": "SUM(amount)", "unit": UNIT,
                "group_by": dict(DIMENSIONS), "scope_filters": sorted(_SCOPE_FILTERS) + ["exclude_distribution"]}

    def raw_query(self, body: dict[str, Any]) -> Any:
        """Full capability: POST any chart/data body (the whole Superset query object) and return the parsed JSON."""
        return self._post_chart_data(body)


def _month_start(d: datetime | date, name: str) -> date:
    d = d.date() if isinstance(d, datetime) else d
    if d.day != 1:
        raise ValueError(f"{name} must be a first-of-month date, got {d}")
    return d


def _filters(scope: Scope) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key, col in _SCOPE_FILTERS.items():
        v = scope.get(key)
        if v is None:
            continue
        out.append({"col": col, "op": "IN", "val": list(v) if isinstance(v, (list, tuple)) else [v]})
    if scope.get("exclude_distribution"):
        out.append({"col": "from_distribution", "op": "==", "val": "false"})
    return out


def _data(raw: Any) -> list[dict[str, Any]]:
    try:
        res = raw["result"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("unexpected Superset response: no result[0]") from exc
    if res.get("error"):
        raise RuntimeError(f"Superset query error: {res['error']}")
    return list(res.get("data") or [])


def _fmt(key: str, value: Any) -> Any:
    if key == "month":  # epoch ms (UTC) -> YYYY-MM
        return datetime.fromtimestamp(value / 1000, timezone.utc).strftime("%Y-%m")
    return value
