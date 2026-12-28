"""What connectors reads of a vendor. vendors.models.Vendor satisfies it; vendors imports the connector
catalog, so connectors cannot import vendors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class ToolLike(Protocol):
    server: str
    name: str
    access: str


class SkillLike(Protocol):
    name: str


class VendorLike(Protocol):
    id: str
    name: str
    subtype: str | None
    plugin_dir: object | None
    status: str
    categories: list[str]
    tools: Sequence[ToolLike]
    skills: Sequence[SkillLike]
