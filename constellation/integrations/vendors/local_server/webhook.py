"""JSON POSTs to an incoming-webhook URL (WEBHOOK_URL, https only). Both tools write: they deliver messages."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from constellation.integrations.vendors.local_server.exceptions import WebhookError


def post_json(url: str, headers: dict[str, str], body: bytes) -> tuple[int, Any]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - URL from vendor settings
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def _url() -> str:
    url = os.environ.get("WEBHOOK_URL")
    if not url:
        raise WebhookError("WEBHOOK_URL is not set in the vendor login")
    if not url.startswith("https://"):
        raise WebhookError("the webhook URL must be https")
    return url


def check() -> dict[str, Any]:
    """Checks the URL is set and https; it does not post (posting would deliver a message)."""
    _url()
    return {"ok": True}


def post(body: Any, headers: dict[str, str] | None = None) -> dict[str, Any]:
    status, data = post_json(_url(), {"Content-Type": "application/json", **(headers or {})}, json.dumps(body).encode())
    if status >= 400:
        raise WebhookError(f"the webhook returned HTTP {status}")  # never echo the URL: it is the secret
    return {"status": status, "response": data}


def send(text: str, thread: str | None = None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {**(payload or {}), "text": text}
    if thread:
        body["thread"] = thread
    return post(body)
