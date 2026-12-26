"""Tools about repositories: start a scan from chat, and (in onboarding) read the files of the checkout."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from constellation import links
from constellation.redaction import scrub, scrub_obj
from constellation.tools.catalog import NUMBER, STRING, ToolCall, ToolDef, ToolFailure, has_repo, in_chat, talking

MAX_FILE_CHARS = 20_000
MAX_LISTED_FILES = 300
SKIPPED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}
MAX_HITS = 50
MAX_SEARCHED_BYTES = 500_000
# files that hold secrets: never listed, read or searched, whatever redaction would do with them
SECRET_DIRS = {".git", ".ssh", ".aws", ".gnupg"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", ".sqlite", ".db"}
SECRET_NAMES = {".npmrc", ".netrc", ".pypirc", ".htpasswd", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
SECRET_FILE = re.compile(r"(secret|credential)s?(\.(json|ya?ml|toml|env|txt|ini|cfg|properties))?$")


def _is_secret(relative: Path) -> bool:
    name = relative.name.lower()
    if name.startswith(".env"):
        return name not in (".env.example", ".env.sample")
    return (bool(SECRET_DIRS & set(relative.parts)) or relative.suffix.lower() in SECRET_SUFFIXES
            or name in SECRET_NAMES or name.endswith(".env") or bool(SECRET_FILE.search(name)))


def _inside(root: str, relative: str) -> Path:
    """The real path of `relative` inside a checkout; refuses anything outside it, symlinks included."""
    base = Path(os.path.realpath(root))
    path = Path(os.path.realpath(base / (relative or ".")))
    if not path.is_relative_to(base):
        raise ToolFailure("that path is outside the repository")
    if _is_secret(path.relative_to(base)):
        raise ToolFailure("that file may hold secrets and is never read")
    return path


def _files(root: str, start: Path):
    """(relative path, real path) of every readable file under `start`, in order."""
    base = Path(os.path.realpath(root))
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS | SECRET_DIRS)
        for name in sorted(filenames):
            relative = (Path(dirpath) / name).relative_to(base)
            try:
                real = _inside(root, str(relative))  # a symlink may point outside, or at a secret
            except ToolFailure:
                continue
            yield str(relative), real


def _list(root: str, relative: str) -> dict[str, Any]:
    start = _inside(root, relative)
    if not start.is_dir():
        raise ToolFailure("not a directory")
    found: list[str] = []
    for path, _real in _files(root, start):
        found.append(path)
        if len(found) >= MAX_LISTED_FILES:
            return {"files": found, "truncated": True}
    return {"files": found, "truncated": False}


def _read(root: str, relative: str, offset: int) -> dict[str, Any]:
    path = _inside(root, relative)
    if not path.is_file():
        raise ToolFailure("no such file")
    text = path.read_text(encoding="utf-8", errors="replace")
    chunk = text[offset:offset + MAX_FILE_CHARS]
    more = offset + MAX_FILE_CHARS < len(text)
    return {"text": scrub(chunk), "next_offset": offset + MAX_FILE_CHARS if more else None}


def list_repo_files(call: ToolCall) -> Any:
    return _list(call.context.repo_root or "", call.args.get("path", "."))


def read_repo_file(call: ToolCall) -> Any:
    return _read(call.context.repo_root or "", call.args["path"], max(0, int(call.args.get("offset", 0))))


# ------------------------------------------------------------------ the code of an application, from chat

def _checkout(call: ToolCall) -> str:
    """The checkout of the application asked about. A run about one application may also read the applications
    it talks to, one hop away; nothing else."""
    graph, app_id = call.services.graph, str(call.args.get("app_id") or "")
    about = call.context.application_id
    if about and app_id != about and app_id not in links.neighbour_apps(graph, about):
        raise ToolFailure(f"{app_id} is not connected to {about}; propose the link first")
    allowed = Path(os.path.realpath(os.environ.get("CONSTELLATION_REPOS_ROOT") or "/repos"))
    for edge, repo in graph.neighbors(app_id, edge_types=["contains"], direction="in"):
        path = repo.props.get("path") if not edge.tombstoned else None
        if path and Path(os.path.realpath(path)).is_relative_to(allowed) and os.path.isdir(path):
            return str(path)
    raise ToolFailure(f"no checkout of {app_id} on this machine")


def list_code(call: ToolCall) -> Any:
    return _list(_checkout(call), call.args.get("path", "."))


def read_code(call: ToolCall) -> Any:
    return _read(_checkout(call), call.args["path"], max(0, int(call.args.get("offset", 0))))


def search_code(call: ToolCall) -> Any:
    root, query = _checkout(call), str(call.args.get("query") or "").lower()
    if len(query) < 2:
        raise ToolFailure("query is required (at least 2 characters)")
    hits: list[dict[str, Any]] = []
    for path, real in _files(root, _inside(root, ".")):
        if real.stat().st_size > MAX_SEARCHED_BYTES:
            continue
        for n, line in enumerate(real.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if query in line.lower():
                hits.append({"path": path, "line": n, "text": scrub(line.strip()[:200])})
                if len(hits) >= MAX_HITS:
                    return {"hits": hits, "truncated": True}
    return {"hits": hits, "truncated": False}


def list_outbound_calls(call: ToolCall) -> Any:
    app_id = call.args.get("app_id") or call.context.application_id
    found = [c for c in links.outbound_calls(call.services.graph) if not app_id or c["app_id"] == app_id]
    return scrub_obj({"calls": found[:200], "truncated": len(found) > 200})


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
            start_scan, talking),
    ToolDef("list_code", "The files of an application's repository.", {"app_id": STRING, "path": STRING},
            ["app_id"], True, list_code, in_chat),
    ToolDef("read_code", "One file of an application's repository (secret files are never readable).",
            {"app_id": STRING, "path": STRING, "offset": NUMBER}, ["app_id", "path"], True, read_code, in_chat),
    ToolDef("search_code", "Lines containing a text in an application's repository.",
            {"app_id": STRING, "query": STRING}, ["app_id", "query"], True, search_code, in_chat),
    ToolDef("list_outbound_calls", "HTTP calls found in code, where each is made (path:line) and which app it "
            "is already linked to. Read the unlinked ones to find links.", {"app_id": STRING}, [], True,
            list_outbound_calls, lambda context: in_chat(context) or has_repo(context)),
]
