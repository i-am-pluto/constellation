"""/api/vendors: onboard a vendor (an MCP server or a Claude plugin), inspect it, keep it up to date."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from constellation.integrations.connectors import catalog
from constellation.integrations.vendors import client as vendor_client, oauth, service, tokens
from constellation.integrations.vendors.dependencies import get_vendor_store
from constellation.integrations.vendors.exceptions import BundleError, SecretKeyMissing, VendorExists, VendorNotFound
from constellation.integrations.vendors.models import StoredLogin, Vendor
from constellation.integrations.vendors.schemas import LoginStart, StaticToken, ToolTest, VendorCreate, VendorPatch
from constellation.integrations.vendors.store import VendorStore

router = APIRouter(prefix="/api/vendors", tags=["vendors"])

ENV_NAME = r"^[A-Z_][A-Z0-9_]*$"


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def _get(store: VendorStore, vendor_id: str) -> Vendor:
    try:
        return store.get(vendor_id)
    except VendorNotFound:
        raise _error(404, "vendor_not_found", f"no vendor {vendor_id!r}") from None


@router.get("")
def list_vendors(store: VendorStore = Depends(get_vendor_store)) -> list[Vendor]:
    return store.list()


@router.get("/catalog")
def vendor_catalog() -> list[dict[str, Any]]:
    """Vendors that can be added in one step: built-in local bundles and pinned official plugins."""
    return catalog.CATALOG


@router.post("", status_code=201)
async def add_vendor(body: VendorCreate, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    subtype = body.catalog or None
    if body.catalog:
        try:
            entry = catalog.catalog_entry(body.catalog)
        except KeyError:
            raise _error(404, "not_in_catalog", f"no catalog entry {body.catalog!r}") from None
        body = VendorCreate(**{k: entry[k] for k in ("source", "kind", "name", "ref", "subdir", "categories")}
                            | body.model_dump(exclude_unset=True, exclude={"catalog"}))
    if not body.source or not body.kind:
        raise _error(422, "source_required", "give a catalog id, or a source and a kind")
    try:
        return await service.add(store, source=body.source, kind=body.kind, name=body.name,
                                 categories=body.categories, ref=body.ref, subdir=body.subdir, subtype=subtype)
    except BundleError as exc:
        raise _error(422, "bad_bundle", str(exc)) from None
    except VendorExists:
        raise _error(409, "vendor_exists", "a vendor with this name already exists; update it instead") from None


@router.get("/{vendor_id}")
def get_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return _get(store, vendor_id)


@router.post("/{vendor_id}/inspect")
async def inspect_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return store.save(await service.inspect_with_logins(store, _get(store, vendor_id)))


@router.post("/{vendor_id}/update")
async def update_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    """Fetch the plugin again from its source, then inspect; drift says what changed."""
    try:
        vendor = await asyncio.to_thread(service.refetch, _get(store, vendor_id))
    except BundleError as exc:
        raise _error(422, "bad_bundle", str(exc)) from None
    return store.save(await service.inspect_with_logins(store, vendor))


def _servers_with_settings(vendor: Vendor, settings: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    """The server configs with the person's environment settings merged in."""
    servers = {name: dict(config) for name, config in vendor.servers.items()}
    for server, env in settings.items():
        if server not in servers:
            raise _error(422, "unknown_server", f"vendor {vendor.id} has no server {server!r}")
        if not all(re.match(ENV_NAME, key) for key in env):
            raise _error(422, "bad_setting", "setting names are environment variable names (A-Z, 0-9, _)")
        servers[server]["env"] = {**(servers[server].get("env") or {}), **env}
    return servers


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
        update["servers"] = _servers_with_settings(vendor, body.settings)
    vendor = vendor.model_copy(update=update)
    if body.disabled is True:
        vendor = vendor.model_copy(update={"status": "disabled"})
    elif body.disabled is False and vendor.status == "disabled":
        vendor = await service.inspect_with_logins(store, vendor.model_copy(update={"status": "added"}))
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
        tokens.save(vendor_id, body.server, StoredLogin(kind="static", secret={"token": body.token},
                                                               header=body.header, env_var=body.env_var),
                    store.database_url)
    except SecretKeyMissing as exc:
        raise _error(409, "secret_key_missing", str(exc)) from None
    return store.save(await service.inspect_with_logins(store, vendor.model_copy(update={"auth": "token"})))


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
