"""Ids and directories derived from names and paths."""

from __future__ import annotations

from pathlib import PurePosixPath
import re


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9_.-]+", "-", text.lower().lstrip("@")).strip("-")
    return s or "root"


def dir_of(rel: str) -> str:
    d = str(PurePosixPath(rel).parent)
    return "" if d == "." else d
