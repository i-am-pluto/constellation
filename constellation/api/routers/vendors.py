"""/api/vendors: onboard a vendor (an MCP server or a Claude plugin), inspect it, keep it up to date."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from constellation.vendors import service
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


def _get(store: VendorStore, vendor_id: str) -> Vendor:
    try:
        return store.get(vendor_id)
    except VendorNotFound:
        raise _error(404, "vendor_not_found", f"no vendor {vendor_id!r}") from None


class VendorCreate(BaseModel):
    source: str = Field(min_length=1, description="plugin: a directory or git URL; mcp: the server URL")
    kind: VendorKind
    name: str | None = None
    categories: list[str] = Field(default_factory=list)
    ref: str | None = None
    subdir: str | None = None


class VendorPatch(BaseModel):
    categories: list[str] | None = None
    tool_access: dict[str, ToolAccess] | None = None  # "server:tool" -> read | write
    disabled: bool | None = None


@router.get("")
def list_vendors(store: VendorStore = Depends(get_vendor_store)) -> list[Vendor]:
    return store.list()


@router.post("", status_code=201)
async def add_vendor(body: VendorCreate, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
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
    vendor = await service.inspect(service.place_plugin(vendor))
    return store.save(vendor)


@router.get("/{vendor_id}")
def get_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return _get(store, vendor_id)


@router.post("/{vendor_id}/inspect")
async def inspect_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    return store.save(await service.inspect(_get(store, vendor_id)))


@router.post("/{vendor_id}/update")
async def update_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Vendor:
    """Fetch the plugin again from its source, then inspect; drift says what changed."""
    try:
        vendor = await asyncio.to_thread(service.refetch, _get(store, vendor_id))
    except BundleError as exc:
        raise _error(422, "bad_bundle", str(exc)) from None
    return store.save(await service.inspect(vendor))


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
    vendor = vendor.model_copy(update=update)
    if body.disabled is True:
        vendor = vendor.model_copy(update={"status": "disabled"})
    elif body.disabled is False and vendor.status == "disabled":
        vendor = await service.inspect(vendor.model_copy(update={"status": "added"}))
    return store.save(vendor)


@router.delete("/{vendor_id}", status_code=204)
def delete_vendor(vendor_id: str, store: VendorStore = Depends(get_vendor_store)) -> Response:
    vendor = _get(store, vendor_id)
    store.delete(vendor_id)
    service.remove_files(vendor)
    return Response(status_code=204)
