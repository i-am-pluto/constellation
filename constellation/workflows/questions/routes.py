"""Questions API: list open questions (by group or by exact subject) and answer them."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from constellation.graph.model.exceptions import GraphValidationError
from constellation.workflows.questions.dependencies import get_question_service
from constellation.workflows.questions.exceptions import QuestionClosed, QuestionNotFound
from constellation.workflows.questions.models import Answer, Question, QuestionStatus
from constellation.workflows.questions.schemas import AnswerBody
from constellation.workflows.questions.service import QuestionService

router = APIRouter(prefix="/api/questions", tags=["questions"])


@router.get("")
def list_questions(group: str | None = None, subject_id: str | None = None,
                   status: QuestionStatus | None = QuestionStatus.OPEN,
                   svc: QuestionService = Depends(get_question_service)) -> list[Question]:
    """`group` also matches the groups under it; `subject_id` matches only questions about that exact node or edge."""
    return svc.list_questions(group=group, subject_id=subject_id, status=status)


@router.post("/{question_id:path}/answer")
def answer_question(question_id: str, body: AnswerBody,
                    svc: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    try:
        q, target = svc.answer(Answer(question_id=question_id, action=body.action, value=body.value,
                                      answered_by=body.answered_by))
    except QuestionNotFound:
        raise HTTPException(404, "question not found")
    except QuestionClosed:
        raise HTTPException(409, "question already closed")
    except (ValueError, GraphValidationError) as e:
        raise HTTPException(422, str(e))
    return {"question": q.model_dump(mode="json"),
            "target": target.model_dump(mode="json") if target is not None else None}
