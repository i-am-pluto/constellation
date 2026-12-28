"""Comparable forms of route paths and HTTP client URLs."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_PLACEHOLDER = re.compile(r"\{[^}]*\}|<[^>]*>|:\w+")


def normalize_path(p: str) -> str:
    p = p.split("?", 1)[0].split("#", 1)[0]
    p = _PLACEHOLDER.sub("{}", p)
    p = re.sub(r"/+", "/", p)
    if not p.startswith("/"):
        p = "/" + p
    return p.rstrip("/") or "/"


def split_url(url: str) -> tuple[str | None, str] | None:
    """(host or None, normalized path). None when the URL is not path-like."""
    if re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        u = urlsplit(url.replace("{}", "x"))
        host = (u.hostname or "").lower() or None
        raw = url.split("://", 1)[1]
        path = raw[raw.find("/"):] if "/" in raw else "/"
        return host, normalize_path(path)
    if url.startswith("{}/"):  # leading base-url variable, e.g. `${API}/users`
        url = url[2:]
    if not url.startswith("/"):
        return None
    return None, normalize_path(url)
