"""Why a task cannot be read or moved."""

from __future__ import annotations


class TaskNotFound(KeyError):
    pass


class InvalidTransition(ValueError):
    pass


class StatusConflict(Exception):
    """expected_status did not match the stored status (concurrent move)."""

    def __init__(self, expected: str, actual: str) -> None:
        super().__init__(f"expected status {expected!r} but task is {actual!r}")
        self.actual = actual
