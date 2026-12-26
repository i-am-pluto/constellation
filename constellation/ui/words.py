"""How the pages say things to people: times and certainty in words. Agents still read the exact values."""

from __future__ import annotations

from datetime import datetime, timezone


def ago(value: datetime | str | None, now: datetime | None = None) -> str:
    """"3 hours ago". Strings are "YYYY-MM-DD HH:MM" (or ISO) in UTC."""
    if not value or value == "-":
        return "never"
    when = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    seconds = ((now or datetime.now(timezone.utc)) - when).total_seconds()
    if seconds < 90:
        return "just now"
    for size, unit, limit in ((60, "minute", 3600), (3600, "hour", 86400)):
        if seconds < limit:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    days = int(seconds // 86400)
    if days == 1:
        return "yesterday"
    return f"{days} days ago" if days < 45 else f"{when.day} {when:%b %Y}"


def sure(confidence: float) -> str:
    return "sure" if confidence >= 0.9 else "fairly sure" if confidence >= 0.7 else "not confirmed"
