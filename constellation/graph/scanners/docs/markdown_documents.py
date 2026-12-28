"""Reading a markdown document: its title, date and body, and what kind of document it is."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def classify_doc(path: str, title: str) -> str | None:
    """The kind by the file's name and folders, else by its title; None when it is none of them."""
    return _kind_from_path(PurePosixPath(path)) or _kind_from_title(title.lower())


def _kind_from_path(p: PurePosixPath) -> str | None:
    name = p.stem.lower()
    parts = [x.lower() for x in p.parts[:-1]]
    if name.startswith("readme"):
        return "readme"
    if name in ("agents", "claude") and not parts:  # the repository's guide for coding agents
        return "agent-guide"
    if any(x in ("adr", "adrs", "decisions") or x.startswith("adr") for x in parts) or re.match(r"adr[-_ ]?\d", name):
        return "adr"
    if any(x in ("runbook", "runbooks", "playbooks", "oncall") for x in parts) or "runbook" in name or "playbook" in name:
        return "runbook"
    if any(x in ("architecture", "design") for x in parts) or any(k in name for k in ("architecture", "design")):
        return "architecture"
    return None


def _kind_from_title(title: str) -> str | None:
    if "runbook" in title or "playbook" in title:
        return "runbook"
    if "architecture" in title:
        return "architecture"
    if re.match(r"(adr[-\s]?\d+|decision record)", title):
        return "adr"
    return None


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str | None, list[str]]:
    """Return (title, front-matter date or None, body lines without code fences)."""
    meta, lines = _split_front_matter(text.splitlines())
    body = _without_code_fences(lines)
    title = meta.get("title") or _first_h1(body)
    date = meta.get("last_updated") or meta.get("updated") or meta.get("date")
    return title or fallback_title, date, body


def _split_front_matter(lines: list[str]) -> tuple[dict[str, str], list[str]]:
    """(front-matter keys, remaining lines); an unclosed front matter is part of the body."""
    meta: dict[str, str] = {}
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                for ln in lines[1:i]:
                    k, sep, v = ln.partition(":")
                    if sep:
                        meta[k.strip().lower()] = v.strip().strip("\"'")
                return meta, lines[i + 1:]
    return meta, lines


def _without_code_fences(lines: list[str]) -> list[str]:
    body: list[str] = []
    fenced = False
    for ln in lines:
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced:
            body.append(ln)
    return body


def _first_h1(body: list[str]) -> str:
    for ln in body:
        m = HEADING.match(ln)
        if m and len(m.group(1)) == 1:
            return m.group(2)
    return ""
