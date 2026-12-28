"""Vendors pages: the list with the one-step catalog, and one vendor's tools, skills, login and test.

The pages are shells; vendors.js fills them from /api/vendors so the page and the API never disagree."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()

VENDOR_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@router.get("/vendors", response_class=HTMLResponse)
def vendors_page(request: Request) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, "vendors/index.html", {"active": "/vendors"})


@router.get("/vendors/{vendor_id}", response_class=HTMLResponse)
def vendor_page(request: Request, vendor_id: str) -> HTMLResponse:
    if not VENDOR_ID.match(vendor_id):
        raise HTTPException(404, "no such vendor")
    return request.app.state.templates.TemplateResponse(request, "vendors/detail.html",
                                                        {"active": "/vendors", "vendor_id": vendor_id})
