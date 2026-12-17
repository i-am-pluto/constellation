"""ask_user tool (T97). Contract: tasks/CONTRACTS.md section 8.5 / 8.6."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.connectors.scrub import scrub, scrub_obj
from constellation.questions.models import Answer
from constellation.questions.service import QuestionClosed
from constellation.sessions.models import AskAnswer, AskKind, AskRequest, EventType, JobStatus, can_move


@dataclass
class SessionContext:
    """What `onboarding_registry(..., session=...)` needs to register ask_user."""

    broker: Any
    events: Any
    jobs: Any
    questions: Any  # QuestionService
    job_id: str


class AskUser:
    def __init__(self, broker: Any, events: Any, jobs: Any, questions: Any, gate: Any, job_id: str) -> None:
        self.broker = broker
        self.events = events
        self.jobs = jobs
        self.questions = questions
        self.gate = gate
        self.job_id = job_id

    # -- db helpers ---------------------------------------------------------------------------
    def _conn(self):
        return psycopg.connect(self.questions.store.database_url, row_factory=dict_row)

    def _group(self) -> str:
        job = self.jobs.get(self.job_id)
        app = (job.subject_id if job else None) or (job.params.get("application_id") if job else None) or "session"
        return f"{app}/session"

    def _find(self, req: AskRequest, text: str) -> tuple[str, bool] | None:
        """An earlier question of this job with the same kind and text: (id, answered?). Resume uses it
        so the agent is not asked twice; an answered one is returned straight away."""
        with self._conn() as c:
            rows = c.execute("SELECT id, status, text, proposed FROM questions WHERE id LIKE %s ORDER BY created_at",
                             (f"ask:{self.job_id}:%",)).fetchall()
        best: tuple[str, bool] | None = None
        for r in rows:
            if r["text"] == text and (r["proposed"] or {}).get("_kind") == req.kind.value:
                best = (r["id"], r["status"] != "open")
                if best[1]:
                    break
        return best

    def _stored_answer(self, qid: str) -> AskAnswer | None:
        with self._conn() as c:
            r = c.execute("SELECT action, value, answered_by FROM answers WHERE question_id = %s "
                          "ORDER BY answered_at DESC LIMIT 1", (qid,)).fetchone()
        return AskAnswer(question_id=qid, action=r["action"], value=r["value"]) if r else None

    def _create(self, req: AskRequest, text: str) -> str:
        with self._conn() as c:
            n = c.execute("SELECT count(*) AS n FROM questions WHERE id LIKE %s",
                          (f"ask:{self.job_id}:%",)).fetchone()["n"] + 1
            qid = f"ask:{self.job_id}:{n}"
            proposed = {**scrub_obj(req.proposed), "_kind": req.kind.value}
            subject = req.target_id or (req.proposed.get("source") if req.kind == AskKind.PRIVACY_GRANT else None) \
                or self._group().split("/")[0]
            c.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                      " VALUES (%s,%s,%s,%s,%s,0)", (qid, self._group(), subject, text, Jsonb(proposed)))
        return qid

    # -- applying answers ---------------------------------------------------------------------
    def _apply(self, req: AskRequest, qid: str, ans: AskAnswer) -> None:
        """Write the answer unless the answer route already did (question closed)."""
        user = ans.answered_by or "user"
        if req.kind == AskKind.CONFIRM_FACT and req.target_id:
            value = ans.value if isinstance(ans.value, dict) else None
            try:
                self.questions.answer(Answer(question_id=qid, action=ans.action, value=value, answered_by=user))
            except QuestionClosed:
                pass
            return
        if req.kind == AskKind.PRIVACY_GRANT and ans.action in ("accept", "edit"):
            self.gate.store.grant(req.proposed["source"], by=user)
        status = "dismissed" if ans.action == "reject" else "answered"
        with self._conn() as c:
            if c.execute("SELECT status FROM questions WHERE id = %s", (qid,)).fetchone()["status"] != "open":
                return
            c.execute("INSERT INTO answers (question_id, action, value, answered_by) VALUES (%s,%s,%s,%s)",
                      (qid, ans.action, Jsonb(ans.value) if ans.value is not None else None, user))
            c.execute("UPDATE questions SET status = %s WHERE id = %s", (status, qid))

    def _set(self, status: JobStatus) -> None:
        cur = self.jobs.get(self.job_id)
        if cur is not None and cur.status != status.value and can_move(cur.status, status):
            self.jobs.set_status(self.job_id, status.value)

    # -- the tool -----------------------------------------------------------------------------
    async def __call__(self, args: dict[str, Any]) -> dict[str, Any]:
        req = AskRequest.model_validate({k: v for k, v in args.items() if v is not None})
        text = scrub(req.text)
        found = self._find(req, text)
        if found and found[1]:  # idempotent resume: already answered
            prior = self._stored_answer(found[0])
            if prior is not None:
                return {"question_id": found[0], "answer": {"action": prior.action, "value": prior.value}}
        if found:
            qid = found[0]  # still open (interrupted earlier): wait again, do not duplicate the row
        else:
            qid = self._create(req, text)
            self.events.append(self.job_id, EventType.QUESTION,
                               {"question_id": qid, "kind": req.kind.value, "text": text,
                                "proposed": req.proposed, "target_id": req.target_id})
        fut = self.broker.register(qid)
        self._set(JobStatus.WAITING_FOR_USER)
        try:
            ans: AskAnswer = await fut
        except BaseException:  # cancelled or failed while waiting: question stays open
            self._set(JobStatus.INTERRUPTED)
            raise
        self._apply(req, qid, ans)
        self.events.append(self.job_id, EventType.ANSWER,
                           {"question_id": qid, "action": ans.action, "value": ans.value})
        self._set(JobStatus.RUNNING)
        return {"question_id": qid, "answer": {"action": ans.action, "value": ans.value}}
