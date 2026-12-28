"""SQL for the `code_facts` table."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from constellation.graph.model.models import CodeFact
from constellation.graph.model.store_connection import GraphConnection, dump_fact, infer_action


def code_fact_id(repo_id: str, kind: str, key: str) -> str:
    return f"{repo_id}|{kind}|{key}"


class CodeFactRows(GraphConnection):
    def get_code_fact(self, repo_id: str, kind: str, key: str, *, include_tombstoned: bool = True) -> CodeFact | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM code_facts WHERE repo_id=%s AND kind=%s AND key=%s"
                + ("" if include_tombstoned else " AND NOT tombstoned"), (repo_id, kind, key),
            ).fetchone()
        return CodeFact(**row) if row else None

    def put_code_facts(self, facts: Sequence[CodeFact], *, actor: str, action: str | None = None,
                       record_events: bool = True) -> int:
        n = 0
        with self.connect() as conn:
            for f in facts:
                before = self._write_code_fact(conn, f)
                after = dump_fact(f)
                if record_events:
                    self._record_event(conn, actor=actor, action=action or infer_action(before, after),
                                       kind="code_fact", target_id=code_fact_id(f.repo_id, f.kind, f.key),
                                       before=before, after=after)
                n += 1
        return n

    @staticmethod
    def _write_code_fact(conn: psycopg.Connection, f: CodeFact) -> dict[str, Any] | None:
        """Upsert one fact under a row lock; returns what was there before."""
        row = conn.execute(
            "SELECT * FROM code_facts WHERE repo_id=%s AND kind=%s AND key=%s FOR UPDATE",
            (f.repo_id, f.kind, f.key),
        ).fetchone()
        before = dump_fact(CodeFact(**row)) if row else None
        conn.execute(
            "INSERT INTO code_facts (repo_id,kind,key,path,props,confidence,source,last_verified_at,"
            "locked,tombstoned) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (repo_id,kind,key) DO UPDATE SET path=EXCLUDED.path, props=EXCLUDED.props,"
            " confidence=EXCLUDED.confidence, source=EXCLUDED.source,"
            " last_verified_at=EXCLUDED.last_verified_at, locked=EXCLUDED.locked,"
            " tombstoned=EXCLUDED.tombstoned",
            (f.repo_id, f.kind, f.key, f.path, Jsonb(f.props), f.confidence, f.source,
             f.last_verified_at, f.locked, f.tombstoned),
        )
        return before

    def list_code_facts(self, repo_id: str, *, kind: str | None = None) -> list[CodeFact]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM code_facts WHERE repo_id=%s AND NOT tombstoned"
                + (" AND kind=%s" if kind else "") + " ORDER BY kind, key",
                (repo_id, kind) if kind else (repo_id,),
            ).fetchall()
        return [CodeFact(**r) for r in rows]
