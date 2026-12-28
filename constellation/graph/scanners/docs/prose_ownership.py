"""Owners mentioned in prose: OWNERS-style headings and Owner:/Team: lines."""

from __future__ import annotations

import re

from constellation.graph.scanners.docs.markdown_documents import HEADING
from constellation.graph.scanners.docs.parties import PartyDirectory

_OWNER_HEADING = re.compile(r"^(owners?|ownership|owned by|maintainers?|contacts?|points? of contact)\b", re.I)
_OWNER_LINE = re.compile(r"^\s*[-*]?\s*\**(owners?|owned by|maintainers?)\**\s*[:\-]\s*(.+)$", re.I)
_TEAM_LINE = re.compile(r"^\s*[-*]?\s*\**(?:owning )?team\**\s*:\s*(.+)$", re.I)


def prose_owners(body: list[str], parties: PartyDirectory, confidence: float) -> list[str]:
    """Owner party ids mentioned in the body."""
    found: list[str] = []
    in_section = False
    for ln in body:
        h = HEADING.match(ln)
        if h:
            in_section = bool(_OWNER_HEADING.match(h.group(2).strip().strip("*")))
            continue
        m = _OWNER_LINE.match(ln)
        t = _TEAM_LINE.match(ln)
        if m:
            found += parties.from_text(m.group(2), confidence)
        elif t:
            found += _team_line_owners(t.group(1), parties, confidence)
        elif in_section:
            found += parties.from_text(ln, confidence)
    return list(dict.fromkeys(found))


def _team_line_owners(value: str, parties: PartyDirectory, confidence: float) -> list[str]:
    """Owners named after `Team:`; a short plain value is itself the team's name."""
    val = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", value).strip(" *_`")
    toks = parties.from_text(val, confidence)
    if toks:
        return toks
    if val and len(val.split()) <= 4:
        pid = parties.team(val, confidence)
        if pid:
            return [pid]
    return []
