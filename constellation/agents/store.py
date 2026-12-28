"""Postgres persistence for agent definitions and run records."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from constellation.agents.models import AgentDef


def agent_key(agent_def: AgentDef) -> str:
    return agent_def.id.removeprefix("agent:")


class AgentRun(BaseModel):
    id: str
    agent_key: str
    status: str  # running | succeeded | failed | capped
    trigger: str = "manual"
    instruction: str = ""
    steps: int = 0
    cost_usd: float | None = None
    outcome: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AgentStore:
    def __init__(self, database_url: str):
        self.database_url = database_url

    def _conn(self):
        return psycopg.connect(self.database_url, autocommit=True, row_factory=dict_row)

    def save_def(self, agent_def: AgentDef) -> AgentDef:
        key = agent_key(agent_def)
        stored = agent_def.model_copy(update={"id": f"agent:{key}"})
        with self._conn() as c:
            c.execute(
                "INSERT INTO agent_defs (key, definition) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET definition = EXCLUDED.definition, updated_at = now()",
                (key, Jsonb(stored.model_dump(mode="json"))),
            )
        return stored

    def insert_def_if_absent(self, agent_def: AgentDef) -> bool:
        key = agent_key(agent_def)
        stored = agent_def.model_copy(update={"id": f"agent:{key}"})
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO agent_defs (key, definition) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (key, Jsonb(stored.model_dump(mode="json"))),
            )
            return cur.rowcount == 1

    def get_def(self, key: str) -> AgentDef | None:
        with self._conn() as c:
            row = c.execute("SELECT definition FROM agent_defs WHERE key = %s", (key,)).fetchone()
        return AgentDef.model_validate(row["definition"]) if row else None

    def list_defs(self) -> list[AgentDef]:
        with self._conn() as c:
            rows = c.execute("SELECT definition FROM agent_defs ORDER BY key").fetchall()
        return [AgentDef.model_validate(r["definition"]) for r in rows]

    def create_run(self, key: str, instruction: str, trigger: str) -> AgentRun:
        run_id = uuid.uuid4().hex
        with self._conn() as c:
            row = c.execute(
                "INSERT INTO agent_runs (id, agent_key, status, trigger, instruction) "
                "VALUES (%s, %s, 'running', %s, %s) RETURNING *",
                (run_id, key, trigger, instruction),
            ).fetchone()
        return AgentRun.model_validate(row)

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        steps: int,
        cost_usd: float | None,
        outcome: dict[str, Any],
        reason: str | None,
    ) -> AgentRun:
        with self._conn() as c:
            row = c.execute(
                "UPDATE agent_runs SET status=%s, steps=%s, cost_usd=%s, outcome=%s, reason=%s, "
                "finished_at=now() WHERE id=%s RETURNING *",
                (status, steps, cost_usd, Jsonb(outcome), reason, run_id),
            ).fetchone()
        return AgentRun.model_validate(row)

    def fail_running(self, *, trigger: str, reason: str) -> None:
        """Close the runs of this trigger that are still marked running (cut off, for example by a restart)."""
        with self._conn() as c:
            c.execute("UPDATE agent_runs SET status = 'failed', reason = %s, finished_at = now()"
                      " WHERE status = 'running' AND trigger = %s", (reason, trigger))

    def get_run(self, run_id: str) -> AgentRun | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM agent_runs WHERE id = %s", (run_id,)).fetchone()
        return AgentRun.model_validate(row) if row else None
