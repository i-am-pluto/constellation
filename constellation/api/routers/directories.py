"""Add a context directory from the Connections page (chat does the same through a proposal card)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from constellation import directories
from constellation.api.routers.graph import get_graph_service
from constellation.api.routers.vendors import get_vendor_store
from constellation.graph.service import GraphService
from constellation.vendors.store import VendorStore

router = APIRouter(tags=["directories"])


class DirectoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    location: str = Field(min_length=1)
    app_ids: list[str] | None = None


@router.post("/api/directories", status_code=201)
async def add_directory(body: DirectoryBody, graph: GraphService = Depends(get_graph_service),
                        store: VendorStore = Depends(get_vendor_store)) -> dict[str, Any]:
    try:
        vendor = await directories.add(graph, store, body.name, body.location, app_ids=body.app_ids, by="local")
    except ValueError as exc:
        raise HTTPException(422, {"code": "bad_directory", "message": str(exc)}) from None
    return {"vendor_id": vendor.id, "status": str(vendor.status)}
