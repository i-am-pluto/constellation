"""Add a context directory from the Connections page (chat does the same through a proposal card)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from constellation.integrations.directories import service
from constellation.integrations.directories.schemas import DirectoryBody
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService
from constellation.integrations.vendors.dependencies import get_vendor_store
from constellation.integrations.vendors.store import VendorStore

router = APIRouter(tags=["directories"])


@router.post("/api/directories", status_code=201)
async def add_directory(body: DirectoryBody, graph: GraphService = Depends(get_graph_service),
                        store: VendorStore = Depends(get_vendor_store)) -> dict[str, Any]:
    try:
        vendor = await service.add(graph, store, body.name, body.location, app_ids=body.app_ids, by="local")
    except ValueError as exc:
        raise HTTPException(422, {"code": "bad_directory", "message": str(exc)}) from None
    return {"vendor_id": vendor.id, "status": str(vendor.status)}
