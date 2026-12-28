"""Request bodies of the directories API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DirectoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    location: str = Field(min_length=1)
    app_ids: list[str] | None = None
