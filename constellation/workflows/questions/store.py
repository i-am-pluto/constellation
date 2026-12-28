"""SQL for the `questions` and `answers` tables."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.workflows.questions.exceptions import QuestionNotFound
from constellation.workflows.questions.models import Answer, Question, QuestionStatus


def _insert_new(conn: psycopg.Connection, questions: Iterable[Question]) -> None:
    for q in questions:
        conn.execute(
            "INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
            " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
            (q.id, q.group, q.subject_id, q.text, Jsonb(q.proposed), q.confidence))


def _to_question(r: dict[str, Any]) -> Question:
    return Question(id=r["id"], group=r["group_key"], subject_id=r["subject_id"], text=r["text"],
                    proposed=r["proposed"], confidence=r["confidence"],
                    status=QuestionStatus(r["status"]), created_at=r["created_at"])


class QuestionStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def replace_derived(self, wanted: dict[str, Question]) -> None:
        """Insert the new ones of `wanted` and drop open gap/confirm/bind questions that are not in it."""
        with self._connect() as conn:
            _insert_new(conn, wanted.values())
            # only its own kinds: agents' ask: questions and grant: questions stay open until answered
            conn.execute("DELETE FROM questions WHERE status = 'open' AND (id LIKE 'gap:%%' OR id LIKE 'confirm:%%'"
                         " OR id LIKE 'bind:%%') AND NOT (id = ANY(%s))", (list(wanted),))

    def list(self, *, group: str | None, subject_id: str | None, status: QuestionStatus | None) -> list[Question]:
        sql, args = "SELECT * FROM questions WHERE true", []
        if subject_id:
            sql += " AND subject_id = %s"
            args.append(subject_id)
        if group:
            sql += " AND (group_key = %s OR group_key LIKE %s)"
            args += [group, group.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"]
        if status:
            sql += " AND status = %s"
            args.append(status.value)
        with self._connect() as conn:
            rows = conn.execute(sql + " ORDER BY group_key, id", args).fetchall()
        return [_to_question(r) for r in rows]

    def add_if_new(self, questions: Iterable[Question]) -> None:
        with psycopg.connect(self.database_url) as conn:
            _insert_new(conn, questions)

    def asked_in(self, scope: str) -> list[tuple[Question, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT q.*, a.value AS answer FROM questions q LEFT JOIN answers a ON a.question_id = q.id"
                " WHERE q.id LIKE %s ORDER BY q.created_at", (f"ask:{scope}:%",)).fetchall()
        return [(_to_question(r), r["answer"]) for r in rows]

    def add_asked(self, *, scope: str, subject_id: str, group: str, text: str,
                  proposed: dict[str, Any] | None) -> Question:
        """The `ask:<scope>:<n>` question with this text, stored if there is none yet."""
        with self._connect() as conn:
            same = conn.execute("SELECT * FROM questions WHERE id LIKE %s AND text = %s",
                                (f"ask:{scope}:%", text)).fetchone()
            if same is not None:
                return _to_question(same)
            n = conn.execute("SELECT count(*) AS n FROM questions WHERE id LIKE %s", (f"ask:{scope}:%",)).fetchone()["n"]
            row = conn.execute(
                "INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                " VALUES (%s, %s, %s, %s, %s, 0) RETURNING *",
                (f"ask:{scope}:{n + 1}", group, subject_id, text, Jsonb(proposed or {}))).fetchone()
        return _to_question(row)

    def get(self, question_id: str) -> Question:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM questions WHERE id = %s", (question_id,)).fetchone()
        if row is None:
            raise QuestionNotFound(question_id)
        return _to_question(row)

    def close(self, question_id: str, answer: Answer, status: QuestionStatus) -> None:
        """Record the answer and the question's new status together."""
        with psycopg.connect(self.database_url) as conn:
            conn.execute("INSERT INTO answers (question_id, action, value, answered_by)"
                         " VALUES (%s,%s,%s,%s)",
                         (question_id, answer.action, Jsonb(answer.value) if answer.value is not None else None,
                          answer.answered_by))
            conn.execute("UPDATE questions SET status = %s WHERE id = %s", (status.value, question_id))
