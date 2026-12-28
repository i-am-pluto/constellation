"""The vendor store behind the vendor routes."""

from __future__ import annotations

import os

from fastapi import HTTPException, Request

from constellation.integrations.vendors.store import VendorStore


def get_vendor_store(request: Request) -> VendorStore:
    store = getattr(request.app.state, "vendor_store", None)
    if store is None:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        store = request.app.state.vendor_store = VendorStore(url)
    return store
