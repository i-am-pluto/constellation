"""Redaction: run text through `scrub` before it is stored in the graph, logged, or shown to a model."""

from __future__ import annotations

import re
import uuid
from typing import Any

from constellation.shared.config import org_email_domains


def new_id(prefix: str) -> str:
    """A short id. The letter keeps a run of digits from reading as a phone number to this redaction."""
    return f"{prefix}x{uuid.uuid4().hex[:12]}"


_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED:key]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED:token]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b"), "[REDACTED:jwt]"),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "[REDACTED:token]"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{20,})\b"), "[REDACTED:token]"),
    (re.compile(r"(?i)\b((?:[a-z0-9_.-]*)(?:password|passwd|secret|token|api[_-]?key|apikey|access[_-]?key|credential|authorization)[a-z0-9_.-]*)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"']+)"),
     r"\1\2[REDACTED:secret]"),
    (re.compile(r"://([^/\s:@]+):([^/\s@]+)@"), "://[REDACTED:cred]@"),
]
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_LONG_HEX_B64 = re.compile(r"\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{40,}={0,2}")
_LONG_NUMBER = re.compile(r"(?<![\w.])\d(?:[\d \-]{7,}\d)(?![\w])")  # 9+ digits, allowing spaces/dashes


def _email_sub(m: re.Match[str]) -> str:
    return m.group(0) if m.group(1).lower() in org_email_domains() else "[REDACTED:email]"


def _number_sub(m: re.Match[str]) -> str:
    return "[REDACTED:number]" if sum(c.isdigit() for c in m.group(0)) >= 9 else m.group(0)


def scrub(text: str) -> str:
    for pat, repl in _RULES:
        text = pat.sub(repl, text)
    text = _EMAIL.sub(_email_sub, text)
    text = _LONG_HEX_B64.sub("[REDACTED:token]", text)
    return _LONG_NUMBER.sub(_number_sub, text)


def scrub_obj(obj: Any) -> Any:
    """Recursively scrub strings in dicts/lists/tuples."""
    if isinstance(obj, str):
        return scrub(obj)
    if isinstance(obj, dict):
        return {k: scrub_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(scrub_obj(v) for v in obj)
    return obj
