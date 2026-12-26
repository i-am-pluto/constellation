"""Proposals: what the agent suggests changing, stored until a person accepts or rejects it.

The agent never writes the graph or a vendor from a chat. It creates a proposal and carries on; the person
decides on the card in the chat, and the server applies the decision (chat/decisions.py). A proposal is decided
once: `decide` moves it out of `pending` with a compare-and-set, so a second click or a race gets ProposalClosed.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel

ProposalKind = Literal["graph_change", "answer", "vendor_write", "loop", "vendor", "link", "directory"]
ProposalStatus = Literal["pending", "accepted", "rejected", "applied", "failed"]


def new_id(prefix: str) -> str:
    """A short id. The letter keeps a run of digits from reading as a phone number to the event log's redaction."""
    return f"{prefix}x{uuid.uuid4().hex[:12]}"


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


class ProposalNotFound(LookupError):
    pass


class ProposalClosed(RuntimeError):
    """The proposal was already decided."""

    def __init__(self, proposal: Proposal) -> None:
        super().__init__(f"{proposal.id} is already {proposal.status}")
        self.proposal = proposal


# where an edit's value goes in each kind's payload
EDITED_FIELD = {"graph_change": "spec", "answer": "value", "vendor_write": "args", "loop": "spec", "vendor": "catalog_id", "link": "spec", "directory": "spec"}


class ProposalService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def create(self, *, chat_id: str | None, kind: ProposalKind, payload: dict[str, Any], reason: str = "") -> Proposal:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO proposals (id, chat_id, kind, payload, reason) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                (new_id("proposal:"), chat_id, kind, Jsonb(payload), reason)).fetchone()
        return Proposal(**row)

    def get(self, proposal_id: str) -> Proposal:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM proposals WHERE id = %s", (proposal_id,)).fetchone()
        if row is None:
            raise ProposalNotFound(proposal_id)
        return Proposal(**row)

    def list_for_chat(self, chat_id: str, *, status: ProposalStatus | None = None) -> list[Proposal]:
        sql, args = "SELECT * FROM proposals WHERE chat_id = %s", [chat_id]
        if status:
            sql += " AND status = %s"
            args.append(status)
        with self._connect() as conn:
            return [Proposal(**r) for r in conn.execute(sql + " ORDER BY created_at, id", args).fetchall()]

    def decide(self, proposal_id: str, action: Literal["accept", "reject", "edit"], value: Any, by: str) -> Proposal:
        """pending -> accepted (accept, or edit with `value` replacing the proposed spec, answer or args) or
        rejected. Raises ProposalClosed when it is no longer pending."""
        current = self.get(proposal_id)
        payload = current.payload
        if action == "edit":
            payload = {**payload, EDITED_FIELD[current.kind]: value}
            if current.kind == "answer":
                payload["action"] = "edit"
        status = "rejected" if action == "reject" else "accepted"
        with self._connect() as conn:
            row = conn.execute(
                "UPDATE proposals SET status = %s, payload = %s, decided_at = now(), decided_by = %s"
                " WHERE id = %s AND status = 'pending' RETURNING *",
                (status, Jsonb(payload), by, proposal_id)).fetchone()
        if row is None:
            raise ProposalClosed(self.get(proposal_id))
        return Proposal(**row)

    def finish(self, proposal_id: str, status: Literal["applied", "failed"], outcome: dict[str, Any]) -> Proposal:
        with self._connect() as conn:
            row = conn.execute("UPDATE proposals SET status = %s, outcome = %s WHERE id = %s AND status = 'accepted'"
                               " RETURNING *", (status, Jsonb(outcome), proposal_id)).fetchone()
        return Proposal(**row) if row else self.get(proposal_id)
