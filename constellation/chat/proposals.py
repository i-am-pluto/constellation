"""Proposals: what the agent suggests changing, stored until a person accepts or rejects it.

The agent never writes the graph or a vendor from a chat. It creates a proposal and its turn ends; the person
decides on the card in the chat, and the decision is applied by the server (see `decide`, added with the chat
runner). Creating a proposal never blocks the agent.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel

ProposalKind = Literal["graph_change", "answer", "vendor_write"]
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


class ProposalNotFound(LookupError):
    pass


class ProposalService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def create(self, *, chat_id: str | None, kind: ProposalKind, payload: dict[str, Any], reason: str = "") -> Proposal:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO proposals (id, chat_id, kind, payload, reason) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                (f"proposal:{uuid.uuid4().hex[:12]}", chat_id, kind, Jsonb(payload), reason)).fetchone()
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
