"""Where catalog-info.yaml may be written."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request


def get_backstage_root(request: Request) -> Path | None:
    root = getattr(request.app.state, "backstage_repo_root", None)
    return Path(root) if root else None
