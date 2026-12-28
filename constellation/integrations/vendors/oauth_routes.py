"""/oauth: where vendors send the person back after an OAuth login, and Constellation's client metadata."""

from __future__ import annotations

import html

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from constellation.integrations.vendors import oauth
from constellation.integrations.vendors.exceptions import LoginStateUnknown

router = APIRouter(prefix="/oauth", tags=["oauth"])

PAGE = ("<!doctype html><meta charset=utf-8><title>{title}</title>"
        "<body style='font-family:system-ui;margin:3rem'><h1>{title}</h1><p>{text}</p>"
        "<p><a href='/vendors'>Back to vendors</a></p>")


@router.get("/callback", response_class=HTMLResponse)
async def callback(state: str = Query(...), code: str | None = Query(None), error: str | None = Query(None),
                   iss: str | None = Query(None)) -> HTMLResponse:
    if error or not code:
        oauth.PENDING.pop(state, None)
        message = f"The vendor refused the login ({html.escape(error or 'no code')})."
        return HTMLResponse(PAGE.format(title="Login failed", text=message), status_code=400)
    try:
        vendor = await oauth.finish(code, state, iss)
    except LoginStateUnknown:
        return HTMLResponse(PAGE.format(title="Login expired", text="This login link is unknown or was already "
                                        "used. Start the login again from the vendors page."), status_code=400)
    if vendor.status != "ready":
        text = f"Logged in, but the vendor is {html.escape(vendor.status)}: {html.escape(vendor.error or '')}"
        return HTMLResponse(PAGE.format(title="Check the vendor", text=text), status_code=200)
    return HTMLResponse(PAGE.format(title="Connected", text=f"{html.escape(vendor.name)} is connected; "
                                    f"{len(vendor.tools)} tools found."))


@router.get("/client-metadata.json")
def client_metadata() -> dict:
    """The client ID metadata document authorization servers fetch when Constellation uses its URL as client id."""
    return oauth.client_metadata_document()
