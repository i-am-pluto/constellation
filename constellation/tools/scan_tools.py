"""Tools about repositories: start a scan from chat, and (in onboarding) read the files of the checkout."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from constellation.connectors.scrub import scrub
from constellation.tools.catalog import NUMBER, STRING, ToolCall, ToolDef, ToolFailure, has_repo, in_chat

MAX_FILE_CHARS = 20_000
MAX_LISTED_FILES = 300
SKIPPED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}


def _inside_repo(call: ToolCall, relative: str) -> Path:
    """The real path of `relative` inside the run's checkout; refuses anything outside it, symlinks included."""
    root = Path(os.path.realpath(call.context.repo_root or ""))
    path = Path(os.path.realpath(root / (relative or ".")))
    if not path.is_relative_to(root):
        raise ToolFailure("that path is outside the repository")
    return path


def list_repo_files(call: ToolCall) -> Any:
    start = _inside_repo(call, call.args.get("path", "."))
    if not start.is_dir():
        raise ToolFailure("not a directory")
    root = Path(os.path.realpath(call.context.repo_root or ""))
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS)
        for name in sorted(filenames):
            found.append(str((Path(dirpath) / name).relative_to(root)))
            if len(found) >= MAX_LISTED_FILES:
                return {"files": found, "truncated": True}
    return {"files": found, "truncated": False}


def read_repo_file(call: ToolCall) -> Any:
    path = _inside_repo(call, call.args["path"])
    if not path.is_file():
        raise ToolFailure("no such file")
    offset = max(0, int(call.args.get("offset", 0)))
    text = path.read_text(encoding="utf-8", errors="replace")
    chunk = text[offset:offset + MAX_FILE_CHARS]
    more = offset + MAX_FILE_CHARS < len(text)
    return {"text": scrub(chunk), "next_offset": offset + MAX_FILE_CHARS if more else None}


def start_scan(call: ToolCall) -> Any:
    starter = call.services.start_scan
    if starter is None:
        raise ToolFailure("scanning is not available on this server")
    try:
        job_id = starter(call.args["path"], call.args.get("name"))
    except ValueError as exc:  # path outside the repositories root, not a directory, ...
        raise ToolFailure(str(exc)) from None
    return {"job_id": job_id, "status": "started",
            "note": "The scan runs in the background; its progress shows in the chat."}


TOOLS = [
    ToolDef("list_repo_files", "List files in the repository being onboarded (up to 300), optionally under a "
            "directory.", {"path": STRING}, [], True, list_repo_files, has_repo),
    ToolDef("read_repo_file", "Read a file of the repository being onboarded (20,000 characters at a time; pass "
            "next_offset to continue).", {"path": STRING, "offset": NUMBER}, ["path"], True, read_repo_file,
            has_repo),
    ToolDef("start_scan", "Onboard a repository: scan the checkout at `path` (under the repositories root) into "
            "the graph. Returns at once with a job id.", {"path": STRING, "name": STRING}, ["path"], False,
            start_scan, in_chat),
]
