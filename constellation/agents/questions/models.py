"""Questions the graph asks a person, and the answers they give. The logic lives in service.py."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class QuestionStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    DISMISSED = "dismissed"


class Question(BaseModel):
    id: str
    group: str  # grouping key for GET /api/questions?group=
    subject_id: str  # node or edge id the question is about
    text: str
    proposed: dict[str, Any] = Field(default_factory=dict)  # what accept would write
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)  # of the proposed fact
    status: QuestionStatus = QuestionStatus.OPEN
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Answer(BaseModel):
    question_id: str
    action: Literal["accept", "reject", "edit"]
    value: dict[str, Any] | str | None = None  # required for edit; text for a free-text question
    answered_by: str  # user id
