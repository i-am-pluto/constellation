"""/api/vendors: onboard a vendor (an MCP server or a Claude plugin), inspect it, keep it up to date."""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from constellation.vendors import client as vendor_client
from constellation.vendors import library, oauth, service, tokens
from constellation.vendors.secrets import SecretKeyMissing
from constellation.vendors.bundle import BundleError
from constellation.vendors.models import ToolAccess, Vendor, VendorKind
from constellation.vendors.store import VendorExists, VendorNotFound, VendorStore

router = APIRouter(prefix="/api/vendors", tags=["vendors"])


def get_vendor_store(request: Request) -> VendorStore:
    store = getattr(request.app.state, "vendor_store", None)
    if store is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        store = request.app.state.vendor_store = VendorStore(url)
    return store


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


async def _inspect(store: VendorStore, vendor: Vendor) -> Vendor:
    """Inspect with the vendor's stored logins applied."""
    async def prepare(server: str, config: dict[str, Any]) -> dict[str, Any]:
        return await vendor_client.server_config(vendor.id, server, config, store.database_url)

    return await service.inspect(vendor, prepare=prepare)


def _get(store: VendorStore, vendor_id: str) -> Vendor:
    try:
        return store.get(vendor_id)
    except VendorNotFound:
        raise _error(404, "vendor_not_found", f"no vendor {vendor_id!r}") from None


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


ENV_NAME = r"^[A-Z_][A-Z0-9_]*$"


class VendorPatch(BaseModel):
    categories: list[str] | None = None
    # Non-secret settings per server, passed to it as environment variables (e.g. KUBE_CONTEXT, DOCS_ROOT).
    # Secrets go through POST /{id}/token instead, which encrypts them.
    settings: dict[str, dict[str, str]] | None = None
    tool_access: dict[str, ToolAccess] | None = None  # "server:tool" -> read | write
    disabled: bool | None = None


@router.get("")
def list_vendors(store: VendorStore = Depends(get_vendor_store)) -> list[Vendor]:
    return store.list()


@router.get("/catalog")
def vendor_catalog() -> list[dict[str, Any]]:
    """Vendors that can be added in one step: built-in local bundles and pinned official plugins."""
    return library.CATALOG


@router.post("", status_code=201)
async def add_vendor(body: VendorCreate, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    if body.catalog:
        try:
            entry = library.catalog_entry(body.catalog)
        except KeyError:
            raise _error(404, "not_in_catalog", f"no catalog entry {body.catalog!r}") from None
        body = VendorCreate(**{k: entry[k] for k in ("source", "kind", "name", "ref", "subdir", "categories")}
                            | body.model_dump(exclude_unset=True, exclude={"catalog"}))
    if not body.source or not body.kind:
        raise _error(422, "source_required", "give a catalog id, or a source and a kind")
    try:
        vendor = await asyncio.to_thread(service.new_vendor, source=body.source, kind=body.kind, name=body.name,
                                         categories=body.categories, ref=body.ref, subdir=body.subdir)
    except BundleError as exc:
        raise _error(422, "bad_bundle", str(exc)) from None
    try:
        store.add(vendor.model_copy(update={"plugin_dir": None}))  # claim the id before moving files
    except VendorExists:
        service.remove_files(vendor)
        raise _error(409, "vendor_exists", f"a vendor {vendor.id!r} already exists; update it instead") from None
    vendor = await _inspect(store, service.place_plugin(vendor))
    return store.save(vendor)


@router.get("/{vendor_id}")
def get_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return _get(store, vendor_id)


@router.post("/{vendor_id}/inspect")
async def inspect_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return store.save(await _inspect(store, _get(store, vendor_id)))


@router.post("/{vendor_id}/update")
async def update_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    """Fetch the plugin again from its source, then inspect; drift says what changed."""
    try:
        vendor = await asyncio.to_thread(service.refetch, _get(store, vendor_id))
    except BundleError as exc:
        raise _error(422, "bad_bundle", str(exc)) from None
    return store.save(await _inspect(store, vendor))


@router.patch("/{vendor_id}")
async def patch_vendor(vendor_id: str, body: VendorPatch, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    vendor = _get(store, vendor_id)
    update: dict[str, Any] = {}
    if body.categories is not None:
        update["categories"] = sorted(set(body.categories), key=body.categories.index)
    if body.tool_access:
        try:
            vendor = service.set_tool_access(vendor, body.tool_access)
        except KeyError as exc:
            raise _error(422, "unknown_tool", f"no such tool: {exc.args[0]}") from None
    if body.settings:
        servers = {name: dict(config) for name, config in vendor.servers.items()}
        for server, env in body.settings.items():
            if server not in servers:
                raise _error(422, "unknown_server", f"vendor {vendor_id} has no server {server!r}")
            if not all(re.match(ENV_NAME, key) for key in env):
                raise _error(422, "bad_setting", "setting names are environment variable names (A-Z, 0-9, _)")
            servers[server]["env"] = {**(servers[server].get("env") or {}), **env}
        update["servers"] = servers
    vendor = vendor.model_copy(update=update)
    if body.disabled is True:
        vendor = vendor.model_copy(update={"status": "disabled"})
    elif body.disabled is False and vendor.status == "disabled":
        vendor = await _inspect(store, vendor.model_copy(update={"status": "added"}))
    return store.save(vendor)


@router.delete("/{vendor_id}", status_code=204)
def delete_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Response:
    vendor = _get(store, vendor_id)
    store.delete(vendor_id)
    service.remove_files(vendor)
    return Response(status_code=204)


@router.post("/{vendor_id}/login")
async def start_login(vendor_id: str, body: LoginStart, store: VendorStore = Depends(get_vendor_store)) -> dict:
    """Start an OAuth login. Open `authorize_url` in the browser; the vendor sends the person back to
    /oauth/callback. `authorize_url` is null when the stored login still works."""
    vendor = _get(store, vendor_id)
    server = body.server or next((n for n, c in vendor.servers.items() if c.get("type") == "http"), None)
    if server is None:
        raise _error(422, "no_http_server", "this vendor has no http server to log in to")
    try:
        url = await oauth.start(vendor, server, store, client_id=body.client_id, client_secret=body.client_secret)
    except SecretKeyMissing as exc:
        raise _error(409, "secret_key_missing", str(exc)) from None
    except (ValueError, TimeoutError) as exc:
        raise _error(422, "login_failed", str(exc)) from None
    return {"authorize_url": url, "status": "pending" if url else store.get(vendor_id).status}


@router.post("/{vendor_id}/token")
async def save_token(vendor_id: str, body: StaticToken, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    """Store a static token (an API key or personal token) for one server, encrypted, then re-inspect."""
    vendor = _get(store, vendor_id)
    if body.server not in vendor.servers:
        raise _error(422, "unknown_server", f"vendor {vendor_id} has no server {body.server!r}")
    try:
        tokens.save(vendor_id, body.server, tokens.StoredLogin(kind="static", secret={"token": body.token},
                                                               header=body.header, env_var=body.env_var),
                    store.database_url)
    except SecretKeyMissing as exc:
        raise _error(409, "secret_key_missing", str(exc)) from None
    return store.save(await _inspect(store, vendor.model_copy(update={"auth": "token"})))


@router.post("/{vendor_id}/test")
async def test_vendor(vendor_id: str, body: ToolTest, store: VendorStore = Depends(get_vendor_store)) -> dict:
    """Call one read tool to prove the connection works (never a write tool)."""
    vendor = _get(store, vendor_id)
    reads = [t for t in vendor.tools if t.access == "read" and (body.server in (None, t.server))]
    chosen = next((t for t in reads if body.tool in (None, t.name)), None)
    if chosen is None:
        raise _error(422, "no_read_tool", "no matching read tool to test with; inspect the vendor first")
    outcome = await vendor_client.call_tool(vendor_id, chosen.server, chosen.name, body.args, store.database_url)
    return {"tool": chosen.key, **outcome.model_dump()}
