"""Questions for a person: regenerate, list, add and answer them.

Questions come from three derived sources (generation.py): required edges missing per completeness.json
("gap"), live facts below the confidence threshold ("confirm") and connectors that look like one of the added
vendors ("bind"); agents and onboarding also add their own. Question ids are deterministic, so regeneration is
idempotent and an answered/dismissed question is never re-asked. Answers are applied through GraphService as
user writes (answering.py).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from constellation.graph.model.models import Edge, Node
from constellation.graph.model.service import GraphService
from constellation.workflows.questions.answering import apply_answer
from constellation.workflows.questions.exceptions import QuestionClosed
from constellation.workflows.questions.generation import bind_questions, confirm_questions, gap_questions
from constellation.workflows.questions.models import Answer, Question, QuestionStatus
from constellation.workflows.questions.store import QuestionStore
from constellation.integrations.vendors.models import Vendor

SPEC_PATH = Path(__file__).parent / "completeness.json"


def load_spec(path: Path = SPEC_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class QuestionService:
    def __init__(self, graph: GraphService, *, spec: dict[str, Any] | None = None,
                 threshold: float | None = None) -> None:
        self.graph = graph
        self.rows = QuestionStore(graph.store.database_url)
        self.spec = spec or load_spec()
        self.threshold = self.spec.get("threshold", 0.7) if threshold is None else threshold

    def regenerate(self, vendors: Sequence[Vendor] = ()) -> list[Question]:
        """Recompute the gap, confirm and bind questions (`vendors`: every added vendor). Inserts new open ones,
        drops open ones that no longer apply, and never touches answered/dismissed ones or questions it does not
        derive. Returns the open questions."""
        derived = (gap_questions(self.graph, self.spec) + confirm_questions(self.graph, self.threshold)
                   + bind_questions(self.graph, vendors))
        self.rows.replace_derived({q.id: q for q in derived})
        return self.list_questions(status=QuestionStatus.OPEN)

    def list_questions(self, *, group: str | None = None, subject_id: str | None = None,
                       status: QuestionStatus | None = None) -> list[Question]:
        """`group` matches exactly or as an application prefix (`application:x` matches `application:x/owners`);
        `subject_id` matches only questions about that exact node or edge."""
        return self.rows.list(group=group, subject_id=subject_id, status=status)

    def add_if_new(self, questions: Sequence[Question]) -> None:
        """Store questions made elsewhere; an id that already exists (open or closed) is left as it is."""
        self.rows.add_if_new(questions)

    def asked_in(self, scope: str) -> list[tuple[Question, Any]]:
        """The `ask:<scope>:<n>` questions, oldest first, each with its answer's value (None without one)."""
        return self.rows.asked_in(scope)

    def add_question(self, *, scope: str, subject_id: str, group: str, text: str,
                     proposed: dict[str, Any] | None = None) -> Question:
        """Store a question the agent wants a person to answer later. It does not wait for the answer.

        Ids are `ask:<scope>:<n>`; asking the same text again in the same scope returns the existing question.
        """
        return self.rows.add_asked(scope=scope, subject_id=subject_id, group=group, text=text, proposed=proposed)

    def get(self, question_id: str) -> Question:
        return self.rows.get(question_id)

    def answer(self, ans: Answer) -> tuple[Question, Node | Edge | None]:
        """Apply the answer through GraphService (user write) and close the question.
        Raises QuestionNotFound, QuestionClosed, ValueError (bad edit value), GraphValidationError."""
        q = self.get(ans.question_id)
        if q.status != QuestionStatus.OPEN:
            raise QuestionClosed(q.id)
        target, status = apply_answer(self.graph, q, ans)
        self.rows.close(q.id, ans, status)
        return self.get(q.id), target
