"""Docs as Markdown files in a local directory or git checkout (DOCS_ROOT). No network, no credentials."""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BEGIN = "<!-- constellation:begin -->"
END = "<!-- constellation:end -->"
DEFAULT_GLOBS = ["**/*.md", "**/*.markdown"]


def _root() -> Path:
    value = os.environ.get("DOCS_ROOT")
    if not value:
        raise RuntimeError("DOCS_ROOT is not set in the vendor settings")
    root = Path(value).resolve()
    if not root.is_dir():
        raise RuntimeError("DOCS_ROOT is not a directory")
    return root


def _inside(relative: str) -> Path:
    root = _root()
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"path escapes the docs root: {relative!r}")
    return path


def _matches(base: Path, pattern: str) -> list[Path]:
    """Files under `base` matching a glob, kept only when their real path is inside the root: a pattern such as
    "../x/*" or a symlink must not reach files elsewhere."""
    root = _root()
    out = []
    for f in base.glob(pattern):
        real = f.resolve()
        if f.is_file() and root in real.parents and ".git" not in real.relative_to(root).parts:
            out.append(real)
    return out


def _files(path: str = "", prefix: str = "", globs: list[str] | None = None) -> list[Path]:
    root, base = _root(), _inside(path.strip("/"))
    found: set[Path] = set()
    for pattern in globs or DEFAULT_GLOBS:
        found.update(_matches(base, pattern))
    return sorted(f for f in found if f.relative_to(root).as_posix().startswith(prefix.lstrip("/")))


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _git(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(_root()), *args], capture_output=True, text=True, timeout=30)


def check() -> dict[str, Any]:
    try:
        root = _root()
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "git": (root / ".git").exists(), "docs": len(_files())}


def list_docs(path: str = "", prefix: str = "", globs: list[str] | None = None) -> list[dict[str, Any]]:
    root = _root()
    out = []
    for f in _files(path, prefix, globs):
        title = re.search(r"^#\s+(.+)$", _text(f), re.M)
        out.append({"ref": f.relative_to(root).as_posix(), "title": title.group(1).strip() if title else f.stem,
                    "size": f.stat().st_size})
    return out


def read(ref: str) -> str:
    return _text(_inside(ref))


def search(query: str, path: str = "") -> list[dict[str, Any]]:
    root, needle, hits = _root(), query.lower(), []
    for f in _files(path):
        for number, line in enumerate(_text(f).splitlines(), 1):
            if needle in line.lower():
                hits.append({"ref": f.relative_to(root).as_posix(), "line": number, "text": line.strip()})
    return hits


def grep(pattern: str, glob: str = "**/*") -> list[dict[str, Any]]:
    root, rx, hits = _root(), re.compile(pattern), []
    for f in sorted(set(_matches(root, glob))):
        for number, line in enumerate(_text(f).splitlines(), 1):
            if rx.search(line):
                hits.append({"ref": f.relative_to(root).as_posix(), "line": number, "text": line.strip()})
    return hits


def last_updated(ref: str) -> datetime | None:
    path = _inside(ref)
    if not path.is_file():
        return None
    try:
        out = _git(["log", "-1", "--format=%cI", "--", path.relative_to(_root()).as_posix()]).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return datetime.fromisoformat(out) if out else datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


def draft_update(ref: str, facts: dict[str, Any]) -> str:
    """The document with a generated "Graph facts" block added or replaced. Writes nothing."""
    path = _inside(ref)
    current = _text(path) if path.is_file() else ""
    lines = [BEGIN, "## Graph facts (generated; edit via Constellation)"]
    for key in sorted(facts):
        value = facts[key]
        lines.append(f"- **{key}**: {', '.join(map(str, value)) if isinstance(value, (list, tuple)) else value}")
    block = "\n".join([*lines, END])
    existing = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
    if existing.search(current):
        return existing.sub(lambda _: block, current, count=1)
    if not current:
        return f"{block}\n"
    return f"{current}{'' if current.endswith(chr(10)) else chr(10)}\n{block}\n"


def write(ref: str, text: str) -> dict[str, Any]:
    """Replace a document. Agents reach this only through a proposal a person accepted."""
    path = _inside(ref)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return {"written": path.relative_to(_root()).as_posix()}


def history(ref: str, limit: int = 10) -> list[str]:
    """The last commits that touched one document: "<hash> <date> <author> <subject>", newest first.
    Fixed git arguments only: free-form ones can run commands (--open-files-in-pager) or write files (--output)."""
    path = _inside(ref)
    out = _git(["log", f"-n{max(1, min(int(limit), 100))}", "--format=%h %cI %an %s", "--",
                path.relative_to(_root()).as_posix()])
    return out.stdout.splitlines()
