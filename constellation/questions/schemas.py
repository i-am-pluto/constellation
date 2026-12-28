"""Request bodies of the questions API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AnswerBody(BaseModel):
    action: Literal["accept", "reject", "edit"]
    value: dict[str, Any] | None = None
    answered_by: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")
