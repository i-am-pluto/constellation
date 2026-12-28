"""When a document and the code it covers last changed. Stale candidates are recorded as Document
props only (data, no flagging)."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_date(root: Path, *args: str) -> datetime | None:
    if not (root / ".git").exists():
        return None
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI", *args],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    s = out.stdout.strip()
    return datetime.fromisoformat(s) if out.returncode == 0 and s else None


def _parse_date(s: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def covers_path(covers: str, path: str) -> bool:
    return covers == "" or path == covers or path.startswith(covers + "/")


def document_updated(root: Path, path: str, front_matter_date: str | None) -> datetime:
    """Its front-matter date, else its last commit, else the file's modification time."""
    return ((_parse_date(front_matter_date) if front_matter_date else None) or _git_date(root, "--", path)
            or _mtime(root / path))


def _code_changed(root: Path, covers: str, code_paths: list[str]) -> datetime | None:
    under = [p for p in code_paths if covers_path(covers, p)]
    if not under:
        return None
    g = _git_date(root, "--", covers or ".", ":(exclude,glob)**/*.md")
    if g is not None:
        return g
    return max(_mtime(root / p) for p in under)


def freshness_props(root: Path, covers: str, updated: datetime, code_paths: list[str]) -> dict:
    """The dates and stale-candidate props of a document covering the directory `covers`."""
    code_changed = _code_changed(root, covers, code_paths)
    props = {"last_updated": _iso(updated), "covers": covers or "."}
    if code_changed is not None:
        days = (code_changed - updated).days
        props.update(code_last_changed=_iso(code_changed), stale_candidate=days > 0,
                     stale_days=max(days, 0))
    else:
        props.update(code_last_changed=None, stale_candidate=False, stale_days=0)
    return props
