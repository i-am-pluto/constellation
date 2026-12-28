"""Owner mentions (emails, handles, team names) -> Party nodes.

People are stored by first name (or company-email local part / handle as key); non-company emails
are dropped."""

from __future__ import annotations

import re

from constellation.shared.config import org_email_domains
from constellation.graph.model.models import Node, NodeType

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TEAM_HANDLE = re.compile(r"(?<![\w@/])@([\w.-]+)/([\w.-]+)")
_TEAM_PHRASE = re.compile(r"\b([A-Z][\w&-]*(?: [A-Z][\w&-]*){0,3}) [Tt]eam\b")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class PartyDirectory:
    """The Party nodes of one scan."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.nodes: dict[str, Node] = {}

    def team(self, raw: str, confidence: float) -> str | None:
        slug = re.sub(r"-team$", "", _slug(raw))
        if not slug:
            return None
        return self._add(f"party:team:{slug}", slug.replace("-", " ").title(), "team", confidence)

    def person(self, key: str, confidence: float) -> str | None:
        key = key.lower()
        first = re.split(r"[._-]", key)[0]
        if not first:
            return None
        return self._add(f"party:person:{_slug(key)}", first.title(), "person", confidence)

    def _add(self, nid: str, name: str, kind: str, confidence: float) -> str:
        cur = self.nodes.get(nid)
        if cur is None or confidence > cur.confidence:
            self.nodes[nid] = Node(id=nid, type=NodeType.PARTY, name=name, props={"kind": kind},
                                   confidence=confidence, source=self.source)
        return nid

    def from_token(self, tok: str, confidence: float) -> list[str]:
        """Party ids for an owner token (email, @org/team, @handle). Non-company emails are dropped."""
        if "@" in tok and not tok.startswith("@"):
            local, _, domain = tok.partition("@")
            org = org_email_domains()
            if org and domain.lower() not in org:  # an outside address is not an owner
                return []
            pid = self.person(local, confidence)
        else:
            m = _TEAM_HANDLE.fullmatch(tok)
            pid = self.team(m.group(2), confidence) if m else self.person(tok.lstrip("@"), confidence)
        return [pid] if pid else []

    def from_text(self, text: str, confidence: float) -> list[str]:
        out: list[str] = []
        for email in _EMAIL.findall(text):
            out += self.from_token(email, confidence)
        rest = _EMAIL.sub(" ", text)
        for m in _TEAM_HANDLE.finditer(rest):
            out += self.from_token(m.group(0), confidence)
        rest = _TEAM_HANDLE.sub(" ", rest)
        for m in re.finditer(r"(?<![\w@/.])@([A-Za-z0-9][\w-]*)", rest):
            out += self.from_token(m.group(0), confidence)
        for m in _TEAM_PHRASE.finditer(rest):
            pid = self.team(m.group(1), confidence)
            if pid:
                out.append(pid)
        return list(dict.fromkeys(out))
