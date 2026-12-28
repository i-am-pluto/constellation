"""A loop, its schedule and its reports."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


MAX_BUDGET_USD = 3.0  # per application and run: the same cap a chat turn has


class LoopSpec(BaseModel):
    """What a person accepts."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    instruction: str = Field(min_length=1, max_length=4000)
    application_ids: list[str] = Field(min_length=1, max_length=20)
    schedule: Schedule
    max_budget_usd: float = Field(default=MAX_BUDGET_USD, gt=0, le=MAX_BUDGET_USD)


class Loop(LoopSpec):
    id: str
    chat_id: str | None = None
    enabled: bool = True
    running: bool = False
    next_run_at: datetime
    last_run_at: datetime | None = None
    last_status: str | None = None
    created_at: datetime


class Report(BaseModel):
    id: str
    loop_id: str
    application_id: str | None = None
    run_id: str | None = None
    status: str  # ok | partial | no_data | failed
    markdown: str
    created_at: datetime
