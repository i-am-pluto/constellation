"""Postgres persistence of loops and their reports, and the check a plan passes before it becomes a loop."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from constellation.loops.schedule import Schedule, next_run
from constellation.redaction import new_id

MAX_BUDGET_USD = 3.0  # per application and run: the same cap a chat turn has


class LoopSpec(BaseModel):
    """What a person accepts."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    instruction: str = Field(min_length=1, max_length=4000)
    application_ids: list[str] = Field(min_length=1, max_length=20)
    schedule: Schedule
    max_budget_usd: float = Field(default=MAX_BUDGET_USD, gt=0, le=MAX_BUDGET_USD)


class Loop(LoopSpec):
    id: str
    chat_id: str | None = None
    enabled: bool = True
    running: bool = False
    next_run_at: datetime
    last_run_at: datetime | None = None
    last_status: str | None = None
    created_at: datetime


class Report(BaseModel):
    id: str
    loop_id: str
    application_id: str | None = None
    run_id: str | None = None
    status: str  # ok | partial | no_data | failed
    markdown: str
    created_at: datetime


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LoopStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _query(self, sql: str, args: tuple = ()) -> list[dict]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            cursor = conn.execute(sql, args)
            return cursor.fetchall() if cursor.description else []

    def check_plan(self, graph: Any, plan: dict[str, Any]) -> LoopSpec | None:
        """The validated spec, or None for a deletion. ValueError says what is wrong with the plan. The agent's
        proposal and the person's decision go through the same check."""
        loop_id = plan.get("loop_id")
        if loop_id and self.get(loop_id) is None:
            raise ValueError(f"no loop {loop_id!r}")
        if plan.get("delete"):
            if not loop_id:
                raise ValueError("delete needs loop_id")
            return None
        try:
            spec = LoopSpec(**plan)
        except ValidationError as exc:
            error = exc.errors()[0]
            raise ValueError(f"{'.'.join(map(str, error['loc']))}: {error['msg']}") from None
        for app_id in spec.application_ids:
            node = graph.get_node(app_id)
            if node is None or node.type != "application":
                raise ValueError(f"{app_id!r} is not an application in the graph")
        return spec

    def apply_plan(self, graph: Any, plan: dict[str, Any], chat_id: str | None) -> dict[str, Any]:
        spec = self.check_plan(graph, plan)
        if spec is None:
            self.delete(plan["loop_id"])
            return {"deleted": plan["loop_id"]}
        if plan.get("loop_id"):
            return {"id": self.update(plan["loop_id"], spec).id}
        return {"id": self.create(spec, chat_id).id}

    def create(self, spec: LoopSpec, chat_id: str | None) -> Loop:
        row = self._query(
            "INSERT INTO loops (id, name, instruction, application_ids, schedule, max_budget_usd, chat_id,"
            " next_run_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (new_id("loop-"), spec.name, spec.instruction, Jsonb(spec.application_ids),
             Jsonb(spec.schedule.model_dump()), spec.max_budget_usd, chat_id, next_run(spec.schedule, _now())))[0]
        return Loop(**row)

    def update(self, loop_id: str, spec: LoopSpec) -> Loop:
        row = self._query(
            "UPDATE loops SET name = %s, instruction = %s, application_ids = %s, schedule = %s,"
            " max_budget_usd = %s, next_run_at = %s WHERE id = %s RETURNING *",
            (spec.name, spec.instruction, Jsonb(spec.application_ids), Jsonb(spec.schedule.model_dump()),
             spec.max_budget_usd, next_run(spec.schedule, _now()), loop_id))
        if not row:
            raise LookupError(f"no loop {loop_id}")
        return Loop(**row[0])

    def get(self, loop_id: str) -> Loop | None:
        rows = self._query("SELECT * FROM loops WHERE id = %s", (loop_id,))
        return Loop(**rows[0]) if rows else None

    def list(self) -> list[Loop]:
        return [Loop(**r) for r in self._query("SELECT * FROM loops ORDER BY created_at, id")]

    def delete(self, loop_id: str) -> bool:
        return bool(self._query("DELETE FROM loops WHERE id = %s RETURNING id", (loop_id,)))

    def set_enabled(self, loop_id: str, enabled: bool) -> Loop | None:
        """Resuming counts from now, so a long pause does not fire at once."""
        loop = self.get(loop_id)
        if loop is None:
            return None
        upcoming = next_run(loop.schedule, _now()) if enabled else loop.next_run_at
        return Loop(**self._query("UPDATE loops SET enabled = %s, next_run_at = %s WHERE id = %s RETURNING *",
                                  (enabled, upcoming, loop_id))[0])

    def due(self) -> list[Loop]:
        return [Loop(**r) for r in self._query(
            "SELECT * FROM loops WHERE enabled AND NOT running AND next_run_at <= now() ORDER BY next_run_at")]

    def claim(self, loop_id: str, *, only_if_due: bool = False) -> Loop | None:
        """Mark a loop running and move its next run past now (so missed runs collapse into this one).
        None when it is already running, gone, or (only_if_due) no longer due."""
        loop = self.get(loop_id)
        if loop is None:
            return None
        sql = "UPDATE loops SET running = true, next_run_at = %s WHERE id = %s AND NOT running"
        if only_if_due:
            sql += " AND enabled AND next_run_at <= now()"
        rows = self._query(sql + " RETURNING *", (next_run(loop.schedule, _now()), loop_id))
        return Loop(**rows[0]) if rows else None

    def finish(self, loop_id: str, status: str) -> None:
        self._query("UPDATE loops SET running = false, last_run_at = now(), last_status = %s WHERE id = %s",
                    (status, loop_id))

    def add_report(self, loop_id: str, *, application_id: str | None, run_id: str | None, status: str,
                   markdown: str) -> None:
        # selects nothing when the loop was deleted while it ran
        self._query("INSERT INTO loop_reports (id, loop_id, application_id, run_id, status, markdown)"
                    " SELECT %s, id, %s, %s, %s, %s FROM loops WHERE id = %s",
                    (new_id("report-"), application_id, run_id, status, markdown, loop_id))

    def reports(self, loop_id: str, limit: int = 50) -> list[Report]:
        return [Report(**r) for r in self._query(
            "SELECT * FROM loop_reports WHERE loop_id = %s ORDER BY created_at DESC, id LIMIT %s", (loop_id, limit))]

    def report(self, report_id: str) -> Report | None:
        rows = self._query("SELECT * FROM loop_reports WHERE id = %s", (report_id,))
        return Report(**rows[0]) if rows else None

    def previous_report(self, loop_id: str, application_id: str) -> Report | None:
        """The last report that actually read something, to compare the next one with."""
        rows = self._query("SELECT * FROM loop_reports WHERE loop_id = %s AND application_id = %s"
                           " AND status IN ('ok', 'partial') ORDER BY created_at DESC LIMIT 1",
                           (loop_id, application_id))
        return Report(**rows[0]) if rows else None

    def recover(self) -> None:
        """At startup: anything still marked running was cut off."""
        for row in self._query("SELECT id FROM loops WHERE running"):
            self.add_report(row["id"], application_id=None, run_id=None, status="failed",
                            markdown="The run was cut off by a restart. It runs again at its next scheduled time.")
            self.finish(row["id"], "failed")
