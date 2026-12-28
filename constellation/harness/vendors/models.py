"""What Constellation records about a vendor."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

KEY_ENV = "CONSTELLATION_SECRET_KEY"  # the environment variable that seals stored logins

VendorKind = Literal["mcp", "plugin"]
VendorStatus = Literal["added", "needs_login", "ready", "error", "disabled"]
ToolAccess = Literal["read", "write"]


class VendorTool(BaseModel):
    """One tool of a vendor's MCP server. Write tools are hidden from agents; they can only be proposed."""

    server: str
    name: str
    description: str = ""
    access: ToolAccess
    access_overridden: bool = False  # a person set `access`; re-inspection keeps it

    @property
    def key(self) -> str:
        return f"{self.server}:{self.name}"

    @property
    def claude_name(self) -> str:
        """The name the harness gives this tool: mcp__<server>__<tool>."""
        return f"mcp__{self.server}__{self.name}"


class SkillInfo(BaseModel):
    name: str
    description: str = ""
    path: Path  # the SKILL.md file


class Vendor(BaseModel):
    id: str
    name: str
    kind: VendorKind
    source: str  # a local directory or git URL (plugin), or the server URL (mcp)
    ref: str | None = None  # git commit or branch, for git sources
    subdir: str | None = None  # the plugin's folder inside a git repository
    plugin_dir: Path | None = None  # our copy of the plugin
    servers: dict[str, dict[str, Any]] = Field(default_factory=dict)  # MCP server configs by server name
    categories: list[str] = Field(default_factory=list)  # docs, comms, logs, ...: which edges it can serve
    subtype: str | None = None  # the catalog id it was added from; none for an arbitrary URL or directory
    auth: Literal["oauth", "token", "none"] = "none"
    status: VendorStatus = "added"
    tools: list[VendorTool] = Field(default_factory=list)
    skills: list[SkillInfo] = Field(default_factory=list)
    drift: list[str] = Field(default_factory=list)  # what changed at the last inspection
    error: str | None = None
    checked_at: datetime | None = None


class PluginManifest(BaseModel):
    name: str
    description: str = ""
    version: str | None = None
    skills: list[SkillInfo] = Field(default_factory=list)
    servers: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ToolOutcome(BaseModel):
    ok: bool
    content: str = ""
    error: str | None = None


@dataclass
class PendingLogin:
    vendor_id: str
    server: str
    code: asyncio.Future
    finished: asyncio.Future
    task: asyncio.Task | None = None
    started: float = field(default_factory=time.monotonic)


@dataclass
class StoredLogin:
    kind: Literal["oauth", "static"]
    secret: dict[str, Any]  # decrypted {"token": ..., "client": ...}
    token_endpoint: str | None = None
    resource: str | None = None
    header: str | None = None
    env_var: str | None = None
    expires_at: datetime | None = None
