"""Board contracts. Task = graph node (type task); these are its props. Logic is in board/service.py."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class TaskStatus(StrEnum):
    TODO = "todo"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    MR_RAISED = "mr_raised"
    TESTING = "testing"
    MERGED = "merged"
    UAT = "uat"
    PROD = "prod"
    REJECTED = "rejected"


BOARD_COLUMNS: tuple[TaskStatus, ...] = tuple(TaskStatus)


class TaskProps(BaseModel):
    title: str
    status: TaskStatus = TaskStatus.TODO
    source: str  # what produced the task (e.g. "manual", "agent:triage"); not the graph `source`
    dedupe_key: str
    evidence: str = ""  # scrubbed, size-capped
    application_id: str | None = None
    repository_id: str | None = None
    tracker_id: str | None = None  # Connector node id when mirrored (also a tracked_in edge)
    external_ref: str | None = None
    rejection_reason: str | None = None
    labels: list[str] = Field(default_factory=list)
