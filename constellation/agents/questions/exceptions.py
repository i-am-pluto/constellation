"""Why a question cannot be answered."""

from __future__ import annotations


class QuestionNotFound(KeyError):
    pass


class QuestionClosed(ValueError):
    """Question was already answered or dismissed."""
