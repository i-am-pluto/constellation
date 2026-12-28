"""Request and response bodies of the agent routes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RunRequestBody(BaseModel):
    instruction: str | None = None
    prompt: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None


class TranscriptRow(BaseModel):
    seq: int
    role: str
    content: Any
    created_at: datetime
