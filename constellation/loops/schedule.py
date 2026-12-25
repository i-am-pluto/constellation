"""When a loop runs: every N hours, daily at a time, or weekly on a day, in the server's time zone."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Literal

from pydantic import BaseModel, Field, model_validator

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Schedule(BaseModel):
    every: Literal["hours", "day", "week"]
    hours: int | None = Field(default=None, ge=1, le=168)
    at: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"] | None = None

    @model_validator(mode="after")
    def _complete(self) -> "Schedule":
        needed = {"hours": ("hours",), "day": ("at",), "week": ("at", "weekday")}[self.every]
        missing = [name for name in needed if getattr(self, name) is None]
        if missing:
            raise ValueError(f"a schedule with every={self.every} also needs {', '.join(missing)}")
        return self

    def words(self) -> str:
        if self.every == "hours":
            return "every hour" if self.hours == 1 else f"every {self.hours} hours"
        if self.every == "day":
            return f"daily at {self.at}"
        return f"weekly on {self.weekday} at {self.at}"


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
