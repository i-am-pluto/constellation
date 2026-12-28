"""Connectors implied by the annotations of a catalog entity."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

from constellation.graph.model.models import EdgeType

Hint = tuple[str, str, EdgeType, dict[str, Any], str]  # category, subtype, edge type, scope, "app" | "repo"


def _strip_creds(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.username or parts.password:
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    return url


def _hint(key: str, val: str) -> Hint | None:
    if key in ("github.com/project-slug", "gitlab.com/project-slug"):
        return "source", key.split(".")[0], EdgeType.HOSTED_IN, {"project_slug": val}, "repo"
    if key in ("backstage.io/source-location", "backstage.io/managed-by-location"):
        return _location_hint(val)
    if key == "jira/project-key":
        return "tracking", "jira", EdgeType.TRACKED_IN, {"project_key": val}, "app"
    if key == "pagerduty.com/service-id":
        return "alerts", "pagerduty", EdgeType.ALERTS_TO, {"service_id": val}, "app"
    if key.startswith("slack") and key.endswith(("/channel", "/channel-id", "/channel-name")):
        return "comms", "slack", EdgeType.NOTIFIES_VIA, {"channel": val}, "app"
    return None


def _location_hint(val: str) -> Hint | None:
    url = _strip_creds(val.split(":", 1)[1] if val.startswith(("url:", "file:")) else val)
    host = (urlsplit(url).hostname or "").lower()
    sub = "github" if "github" in host else "gitlab" if "gitlab" in host else None
    return ("source", sub, EdgeType.HOSTED_IN, {"location": url}, "repo") if sub else None


def connector_hints(annotations: dict[str, Any]) -> list[Hint]:
    str_ann = {k: v for k, v in annotations.items() if isinstance(v, str) and v}
    hints = (_hint(key.lower(), val) for key, val in str_ann.items())
    return [h for h in hints if h is not None]
