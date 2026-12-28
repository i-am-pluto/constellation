"""Which task status may follow which."""

from __future__ import annotations

from constellation.board.models import TaskStatus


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
