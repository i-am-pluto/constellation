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


# Guarded transitions. prod and rejected are terminal. Moving to rejected needs a reason.
TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.TODO: frozenset({TaskStatus.APPROVED, TaskStatus.REJECTED}),
    TaskStatus.APPROVED: frozenset({TaskStatus.IN_PROGRESS, TaskStatus.TODO, TaskStatus.REJECTED}),
    TaskStatus.IN_PROGRESS: frozenset({TaskStatus.MR_RAISED, TaskStatus.APPROVED, TaskStatus.REJECTED}),
    TaskStatus.MR_RAISED: frozenset({TaskStatus.TESTING, TaskStatus.IN_PROGRESS, TaskStatus.REJECTED}),
    TaskStatus.TESTING: frozenset({TaskStatus.MERGED, TaskStatus.IN_PROGRESS, TaskStatus.REJECTED}),
    TaskStatus.MERGED: frozenset({TaskStatus.UAT}),
    TaskStatus.UAT: frozenset({TaskStatus.PROD}),
    TaskStatus.PROD: frozenset(),
    TaskStatus.REJECTED: frozenset(),
}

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
