"""Run tokens and the address the harness calls /mcp on."""

from __future__ import annotations

import os

from fastapi import Request

from constellation.workflows.tools.run_tokens import RunTokens
from constellation.integrations.vendors.oauth import public_url


def get_run_tokens(request: Request) -> RunTokens:
    tokens = getattr(request.app.state, "run_tokens", None)
    if tokens is None:
        tokens = request.app.state.run_tokens = RunTokens()
    return tokens


def get_base_url() -> str:
    """Where the harness reaches `/mcp`: `CONSTELLATION_INTERNAL_URL` (loopback, when the harness runs on the
    same machine) or else the public URL of this app."""
    return (os.environ.get("CONSTELLATION_INTERNAL_URL") or public_url()).rstrip("/")
