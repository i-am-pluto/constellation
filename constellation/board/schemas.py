"""Request bodies of the task board API."""

from __future__ import annotations

from pydantic import BaseModel, Field

from constellation.board.models import TaskStatus


class TaskCreate(BaseModel):
    title: str = Field(min_length=1)
    source: str = Field(min_length=1)
    dedupe_key: str = Field(min_length=1)
    linked: list[str] = Field(default_factory=list)  # application / repository node ids
    evidence: str = ""
    tracker_id: str | None = None  # tracking connector node id
    external_ref: str | None = None


class TaskMove(BaseModel):
    status: TaskStatus
    expected_status: TaskStatus  # compare-and-set guard
    reason: str | None = None  # required when status == rejected
