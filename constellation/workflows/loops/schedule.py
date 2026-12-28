"""When a loop runs: every N hours, daily at a time, or weekly on a day, in the server's time zone."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo

from constellation.workflows.loops.models import Schedule

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def next_run(schedule: Schedule, after: datetime, tz: tzinfo | None = None) -> datetime:
    """The first run strictly after `after`; `tz` defaults to the server's own zone."""
    if schedule.every == "hours":
        return after + timedelta(hours=schedule.hours)
    local = after.astimezone(tz)
    hour, minute = map(int, schedule.at.split(":"))
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    step = 1
    if schedule.every == "week":
        candidate += timedelta(days=(WEEKDAYS.index(schedule.weekday) - candidate.weekday()) % 7)
        step = 7
    return candidate if candidate > after else candidate + timedelta(days=step)
