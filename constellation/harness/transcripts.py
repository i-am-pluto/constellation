"""Transcript sinks: where a run's messages are recorded. Everything stored goes through scrub_obj first."""

from __future__ import annotations

from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.redaction import scrub_obj

MAX_TOOL_RESULT_CHARS = 4000
TRUNCATION_MARKER = "...[truncated]"


class TranscriptSink(Protocol):
    def append(self, role: str, content: dict[str, Any]) -> None: ...


class NullSink:
    def append(self, role: str, content: dict[str, Any]) -> None:
        return None


def truncate_text(text: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + TRUNCATION_MARKER


class PostgresTranscriptSink:
    """Appends rows for one run id. seq is max+1 under a per-run advisory lock, so it has no gaps."""

    def __init__(self, database_url: str, run_id: str) -> None:
        self.database_url, self.run_id = database_url, run_id

    def append(self, role: str, content: dict[str, Any]) -> None:
        safe = scrub_obj(content)
        with psycopg.connect(self.database_url) as c:  # one transaction; lock released at commit
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.run_id,))
            c.execute(
                "INSERT INTO run_transcripts (run_id, seq, role, content) "
                "SELECT %s, COALESCE(MAX(seq), 0) + 1, %s, %s FROM run_transcripts WHERE run_id = %s",
                (self.run_id, role, Jsonb(safe), self.run_id),
            )


def list_transcript(database_url: str, run_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(database_url, row_factory=dict_row) as c:
        return c.execute(
            "SELECT seq, role, content, created_at FROM run_transcripts WHERE run_id = %s ORDER BY seq",
            (run_id,),
        ).fetchall()
