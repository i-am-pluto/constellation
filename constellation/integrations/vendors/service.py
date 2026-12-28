"""Onboarding and maintaining vendors: add, inspect, update from source, change, remove."""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from constellation.shared.config import data_dir
from constellation.shared.redaction import scrub
from constellation.integrations.vendors import bundle, client as vendor_client
from constellation.integrations.vendors.exceptions import BundleError, LoginExpired, NeedsLogin, VendorExists
from constellation.integrations.vendors.inspect import list_tools, merge_inspection
from constellation.integrations.vendors.models import ToolAccess, Vendor, VendorKind, VendorTool
from constellation.integrations.vendors.store import VendorStore

INSPECT_TIMEOUT_S = 45


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "vendor"


def vendors_dir() -> Path:
    return data_dir() / "vendors"


def new_vendor(*, source: str, kind: VendorKind, name: str | None = None, categories: list[str] | None = None,
               ref: str | None = None, subdir: str | None = None, subtype: str | None = None) -> Vendor:
    """Build a vendor from its source; a plugin is fetched and read now (raises BundleError).
    `subtype` is the catalog id it was added from."""
    if kind == "mcp":
        parsed = urlparse(source)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise BundleError("an MCP vendor's source must be the server's http(s) URL")
        vendor_id = slug(name or parsed.hostname or source)
        return Vendor(id=vendor_id, name=name or vendor_id, kind=kind, source=source, categories=categories or [],
                      subtype=subtype, servers={vendor_id: {"type": "http", "url": source}})
    fetched = bundle.fetch(source, vendors_dir() / ".staging", uuid.uuid4().hex, ref=ref, subdir=subdir)
    try:
        manifest = bundle.read_plugin(fetched)
    except BundleError:
        shutil.rmtree(fetched, ignore_errors=True)
        raise
    vendor_id = slug(name or manifest.name)
    return Vendor(id=vendor_id, name=name or manifest.name, kind=kind, source=source, ref=ref, subdir=subdir,
                  plugin_dir=fetched, servers=manifest.servers, skills=manifest.skills, categories=categories or [],
                  subtype=subtype)


def place_plugin(vendor: Vendor) -> Vendor:
    """Move a freshly fetched plugin from staging to data/vendors/<id> and re-read it there."""
    if vendor.plugin_dir is None:
        return vendor
    dest = vendors_dir() / vendor.id
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(str(vendor.plugin_dir), dest)
    manifest = bundle.read_plugin(dest)  # paths inside servers and skills now point at the final copy
    return vendor.model_copy(update={"plugin_dir": dest, "servers": manifest.servers, "skills": manifest.skills})


async def inspect(vendor: Vendor, prepare: Any = None, auth_for: Any = None) -> Vendor:
    """List every server's tools and update status, tools and drift.

    `prepare(server_name, config) -> config` (async) applies the stored login, and `auth_for(server_name)` may
    return an httpx Auth for an interactive OAuth login. Without them servers are reached as configured.
    """
    if vendor.status == "disabled":
        return vendor
    found, status, error, login_kind = await _list_server_tools(vendor, prepare, auth_for)
    update: dict[str, Any] = {"status": status, "error": error, "auth": login_kind,
                              "checked_at": datetime.now(timezone.utc)}
    if status == "ready":
        tools, drift = merge_inspection(vendor.tools, found)
        update |= {"tools": tools, "drift": drift}
    return vendor.model_copy(update=update)


async def _list_server_tools(vendor: Vendor, prepare: Any, auth_for: Any
                             ) -> tuple[list[VendorTool], str, str | None, str]:
    """(tools found, vendor status, error, login kind) after asking each server in turn."""
    found: list[VendorTool] = []
    status, error, login_kind = "ready", None, vendor.auth
    for server_name, server in vendor.servers.items():
        auth = auth_for(server_name) if auth_for else None
        try:
            config = await prepare(server_name, server) if prepare else server
            # An interactive login waits for the person in the browser, so it gets no inspection timeout.
            listing = list_tools(server_name, config, {}, auth)
            found += await (listing if auth else asyncio.wait_for(listing, INSPECT_TIMEOUT_S))
        except (NeedsLogin, LoginExpired):
            status = "needs_login"
            login_kind = "oauth" if vendor.auth == "none" else vendor.auth
        except Exception as exc:  # unreachable, bad config, server crash: shown on the vendor, not raised
            status, error = "error", scrub(f"{server_name}: {type(exc).__name__}: {exc}")[:500]
            break
    return found, status, error, login_kind


def refetch(vendor: Vendor) -> Vendor:
    """Fetch the plugin again from its source (for updates); servers and skills come from the new copy."""
    if vendor.kind != "plugin":
        return vendor
    dest = bundle.fetch(vendor.source, vendors_dir(), vendor.id, ref=vendor.ref, subdir=vendor.subdir)
    manifest = bundle.read_plugin(dest)
    return vendor.model_copy(update={"plugin_dir": dest, "servers": manifest.servers, "skills": manifest.skills})


def set_tool_access(vendor: Vendor, changes: dict[str, ToolAccess]) -> Vendor:
    """Apply a person's read/write decisions, keyed `server:tool`."""
    known = {t.key for t in vendor.tools}
    unknown = set(changes) - known
    if unknown:
        raise KeyError(", ".join(sorted(unknown)))
    tools = [t.model_copy(update={"access": changes[t.key], "access_overridden": True}) if t.key in changes else t
             for t in vendor.tools]
    return vendor.model_copy(update={"tools": tools})


def remove_files(vendor: Vendor) -> None:
    """Delete our copy of the plugin (only ever inside data/vendors)."""
    if vendor.plugin_dir is not None and Path(vendor.plugin_dir).resolve().is_relative_to(vendors_dir()):
        shutil.rmtree(vendor.plugin_dir, ignore_errors=True)


async def inspect_with_logins(store: VendorStore, vendor: Vendor) -> Vendor:
    """Inspect with the vendor's stored logins applied."""
    async def prepare(server: str, config: dict[str, Any]) -> dict[str, Any]:
        return await vendor_client.server_config(vendor.id, server, config, store.database_url)

    return await inspect(vendor, prepare=prepare)


async def add(store: VendorStore, **fields: Any) -> Vendor:
    """Fetch, store and inspect a new vendor (`fields` as for new_vendor). Raises BundleError or VendorExists."""
    vendor = await asyncio.to_thread(new_vendor, **fields)
    try:
        store.add(vendor.model_copy(update={"plugin_dir": None}))  # claim the id before moving files
    except VendorExists:
        remove_files(vendor)
        raise
    return store.save(await inspect_with_logins(store, place_plugin(vendor)))
