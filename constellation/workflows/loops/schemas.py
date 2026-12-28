"""Request bodies of the loops API."""

from __future__ import annotations

from pydantic import BaseModel


class Enabled(BaseModel):
    enabled: bool


class RunNow(BaseModel):
    """Empty; requiring a JSON body keeps another site's plain form from starting runs."""
