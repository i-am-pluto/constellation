"""A context directory: a repository that describes many applications (owners, clusters, how things are done).
Read only. Settings: CONTEXT_ROOT (the folder), CONTEXT_PULL (set for clones Constellation made itself)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from constellation.shared import safe_files

MAX_CHARS = 20_000
MAX_FILES = 500
MAX_HITS = 50
MAX_BYTES = 500_000
GUIDES = ("DIRECTORY.md", "AGENTS.md", "README.md")


def _root() -> str:
    value = os.environ.get("CONTEXT_ROOT")
    if not value or not Path(value).is_dir():
        raise ValueError("CONTEXT_ROOT is not a directory")
    return value


def _is_text(path: Path) -> bool:
    with path.open("rb") as f:
        return b"\0" not in f.read(4096)


def _texts(path: str = ""):
    root = _root()
    for relative, real in safe_files.files(root, safe_files.inside(root, path)):
        if real.stat().st_size <= MAX_BYTES and _is_text(real):
            yield relative, real


def check() -> dict[str, Any]:
    """Whether the directory can be read."""
    try:
        return {"ok": True, "files": sum(1 for _ in _texts())}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


def guide() -> dict[str, Any]:
    """How this directory is laid out (its DIRECTORY.md, else README). Read this first."""
    if os.environ.get("CONTEXT_PULL"):  # best effort: an unreachable remote leaves the last copy
        subprocess.run(["git", "-C", _root(), "pull", "--ff-only", "--quiet"], capture_output=True, timeout=30)
    for name in GUIDES:
        path = Path(_root()) / name
        if path.is_file() and not path.is_symlink():
            return {"file": name, "guide": path.read_text(encoding="utf-8", errors="replace")[:MAX_CHARS]}
    return {"file": None, "guide": "No guide file. List the files and read a few to learn the layout."}


def list_files(path: str = "") -> dict[str, Any]:
    """The text files of the directory, optionally under one folder."""
    found = [relative for relative, _ in _texts(path)]
    return {"files": found[:MAX_FILES], "truncated": len(found) > MAX_FILES}


def read(path: str, offset: int = 0) -> dict[str, Any]:
    """One file, 20000 characters at a time."""
    real = safe_files.inside(_root(), path)
    if not real.is_file() or not _is_text(real):
        raise ValueError("no such text file")
    text = real.read_text(encoding="utf-8", errors="replace")
    end = max(0, offset) + MAX_CHARS
    return {"text": text[max(0, offset):end], "next_offset": end if end < len(text) else None}


def search(query: str, path: str = "") -> dict[str, Any]:
    """Lines containing a text, across the directory."""
    needle, hits = query.lower(), []
    for relative, real in _texts(path):
        for number, line in enumerate(real.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if needle in line.lower():
                hits.append({"path": relative, "line": number, "text": line.strip()[:200]})
                if len(hits) >= MAX_HITS:
                    return {"hits": hits, "truncated": True}
    return {"hits": hits, "truncated": False}
