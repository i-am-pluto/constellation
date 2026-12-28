"""Request bodies of the vendors API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from constellation.integrations.vendors.models import ToolAccess, VendorKind


class VendorCreate(BaseModel):
    catalog: str | None = None  # an id from GET /api/vendors/catalog; fills in the fields below
    source: str | None = Field(default=None, min_length=1,
                               description="plugin: a directory or git URL; mcp: the server URL")
    kind: VendorKind | None = None
    name: str | None = None
    categories: list[str] = Field(default_factory=list)
    ref: str | None = None
    subdir: str | None = None


class LoginStart(BaseModel):
    server: str | None = None  # default: the vendor's first http server
    client_id: str | None = None  # a client registered with the vendor beforehand, if it needs one
    client_secret: str | None = None


class StaticToken(BaseModel):
    server: str
    token: str = Field(min_length=1)
    header: str | None = None  # default Authorization: Bearer <token>
    env_var: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")  # stdio servers read it from env


class ToolTest(BaseModel):
    server: str | None = None
    tool: str | None = None  # default: the vendor's first read tool
    args: dict[str, Any] = Field(default_factory=dict)


class VendorPatch(BaseModel):
    categories: list[str] | None = None
    # Non-secret settings per server, passed to it as environment variables (e.g. KUBE_CONTEXT, DOCS_ROOT).
    # Secrets go through POST /{id}/token instead, which encrypts them.
    settings: dict[str, dict[str, str]] | None = None
    tool_access: dict[str, ToolAccess] | None = None  # "server:tool" -> read | write
    disabled: bool | None = None
