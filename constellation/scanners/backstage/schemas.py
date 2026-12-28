"""Request bodies of the backstage API."""

from __future__ import annotations

from pydantic import BaseModel


class WriteRequest(BaseModel):
    application_id: str
    path: str = "catalog-info.yaml"  # relative to the configured repo root
    confirm: bool = False
    overwrite: bool = False
