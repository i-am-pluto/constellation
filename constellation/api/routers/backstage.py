"""Backstage catalog-info.yaml drafts. GET returns draft text; POST writes only with confirm=true,
only under an explicitly configured repo root (app.state.backstage_repo_root or the
`get_backstage_root` dependency override). No root configured -> writes are refused."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from constellation.api.routers.graph import get_graph_service
from constellation.graph.service import GraphService
from constellation.scanners.backstage.generate import generate_catalog_info

router = APIRouter()


def get_backstage_root(request: Request) -> Path | None:
    root = getattr(request.app.state, "backstage_repo_root", None)
    return Path(root) if root else None


class WriteRequest(BaseModel):
    application_id: str
    path: str = "catalog-info.yaml"  # relative to the configured repo root
    confirm: bool = False
    overwrite: bool = False


def _draft(svc: GraphService, application_id: str) -> str:
    text = generate_catalog_info(svc, application_id)
    if text is None:
        raise HTTPException(404, f"application not found: {application_id}")
    return text


@router.get("/api/backstage/draft")
def get_draft(application_id: str = Query(...), svc: GraphService = Depends(get_graph_service)) -> Response:
    return Response(_draft(svc, application_id), media_type="application/yaml")


@router.post("/api/backstage/write")
def write_draft(body: WriteRequest, svc: GraphService = Depends(get_graph_service),
                root: Path | None = Depends(get_backstage_root)) -> dict:
    if not body.confirm:
        raise HTTPException(400, "confirm=true is required to write a draft")
    if root is None:
        raise HTTPException(403, "no repo root configured; writing is disabled")
    root = root.resolve()
    if not root.is_dir():
        raise HTTPException(403, "configured repo root is not a directory")
    rel = Path(body.path)
    target = (root / rel).resolve()
    if rel.is_absolute() or root not in target.parents or target.suffix not in (".yaml", ".yml"):
        raise HTTPException(403, "path must be a .yaml/.yml file inside the configured repo root")
    if target.exists() and not body.overwrite:
        raise HTTPException(409, "file exists; pass overwrite=true to replace it")
    text = _draft(svc, body.application_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return {"written": str(target.relative_to(root)), "bytes": len(text.encode())}
