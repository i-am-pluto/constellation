"""Request bodies of the graph API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class NodeCreate(BaseModel):
    id: str
    type: str
    name: str
    props: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)  # user writes force 1.0
    source: str | None = None  # trusted agents only
    last_verified_at: datetime | None = None


class NodePatch(BaseModel):
    name: str | None = None
    props: dict[str, Any] | None = None  # merged into existing props
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None


class EdgeCreate(BaseModel):
    type: str
    src: str
    dst: str
    props: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None
    last_verified_at: datetime | None = None


class ConnectionInfoBody(BaseModel):
    text: str = Field(max_length=20_000)


class EdgePatch(BaseModel):
    props: dict[str, Any] | None = None  # merged into existing props
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None
