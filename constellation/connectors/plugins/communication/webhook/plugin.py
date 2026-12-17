"""Generic JSON-POST webhook communication plugin (fallback when no chat API is available).

``endpoint_ref`` is the NAME of an env var holding the webhook URL (the URL is a secret).
Write-only: ``read`` is unsupported.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable, ClassVar

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.communication.interface import Communication

# transport(url, headers, body_bytes) -> (status, parsed_or_text)
Transport = Callable[[str, dict[str, str], bytes], tuple[int, Any]]


class WebhookError(Exception):
    pass


def _urllib_transport(url: str, headers: dict[str, str], body: bytes) -> tuple[int, Any]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


class WebhookPlugin(SubtypePlugin, Communication):
    category: ClassVar[str] = "communication"
    subtype: ClassVar[str] = "webhook"
    config_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"endpoint_ref": {"type": "string", "description": "NAME of env var holding the webhook URL"}},
        "required": ["endpoint_ref"],
        "scope": {"payload": "optional dict merged into every body", "headers": "optional extra headers (no secrets)"},
    }

    def __init__(self, endpoint_ref: str, transport: Transport | None = None) -> None:
        super().__init__(endpoint_ref)
        self._transport = transport or _urllib_transport

    def _url(self) -> str:
        url = os.environ.get(self.endpoint_ref)
        if not url:
            raise WebhookError(f"env var {self.endpoint_ref!r} is not set")
        if not url.startswith("https://"):
            raise WebhookError("webhook URL must be https")
        return url

    def _post(self, body: Any, extra_headers: dict[str, str] | None = None) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", **(extra_headers or {})}
        status, data = self._transport(self._url(), headers, json.dumps(body).encode())
        if status >= 400:
            raise WebhookError(f"webhook returned HTTP {status}")
        return {"status": status, "response": data}

    def verify(self) -> dict[str, Any]:
        """No network call (a POST would deliver a message): checks the env ref and https only."""
        self._url()
        return {"ok": True}

    def send(self, scope: Scope, message: str, thread: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {**dict(scope.get("payload") or {}), "text": message}
        if thread:
            body["thread"] = thread
        return self._post(body, dict(scope.get("headers") or {}))

    def read(self, scope: Scope, since: datetime | None = None, limit: int = 100) -> list[dict[str, Any]]:
        raise NotImplementedError("webhook is write-only; reading is not supported")

    def raw(self, request: dict[str, Any]) -> Any:
        """POST an arbitrary JSON body: {"json": <any>, "headers": {...}}."""
        return self._post(request.get("json", {}), request.get("headers"))
