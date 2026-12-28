"""What every group of graph SQL shares: one transaction per block, and the history row each write appends."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def dump_fact(model: Any) -> dict[str, Any]:
    return json.loads(model.model_dump_json())


def infer_action(before: dict | None, after: dict) -> str:
    if before is None:
        return "create"
    if after["tombstoned"] and not before["tombstoned"]:
        return "tombstone"
    if before["tombstoned"] and not after["tombstoned"]:
        return "restore"
    if after["locked"] and not before["locked"]:
        return "lock"
    return "update"


class GraphConnection:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection]:
        """One transaction per `with` block (commit on success, rollback on error)."""
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            yield conn

    @staticmethod
    def _record_event(conn: psycopg.Connection, *, actor: str, action: str, kind: str, target_id: str,
                      before: dict | None, after: dict | None) -> None:
        conn.execute(
            "INSERT INTO graph_events (actor, action, target_kind, target_id, before, after)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            (actor, action, kind, target_id,
             Jsonb(before) if before is not None else None, Jsonb(after) if after is not None else None),
        )
