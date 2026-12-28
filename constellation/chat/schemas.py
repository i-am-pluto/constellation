"""Request bodies of the chat API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_TEXT = 8000


class ChatCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    application_id: str | None = None


class MessageBody(BaseModel):
    text: str = Field(max_length=MAX_TEXT)


class ProposalDecision(BaseModel):
    action: Literal["accept", "reject", "edit"]
    value: Any = None
    by: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")
