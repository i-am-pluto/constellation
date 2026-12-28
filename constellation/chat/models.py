"""A proposal waiting for a person's decision, and a chat turn."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


ProposalKind = Literal["graph_change", "answer", "vendor_write", "loop", "vendor", "link", "directory"]
ProposalStatus = Literal["pending", "accepted", "rejected", "applied", "failed"]


class Proposal(BaseModel):
    id: str
    chat_id: str | None
    kind: ProposalKind
    payload: dict[str, Any]
    reason: str = ""
    status: ProposalStatus = "pending"
    outcome: dict[str, Any] | None = None
    created_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None


@dataclass
class Turn:
    n: int
    text: str
