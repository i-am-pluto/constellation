"""Questions API: list open questions (by group or by exact subject) and answer them."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from constellation.config import get_settings
from constellation.graph.service import GraphService, GraphValidationError
from constellation.graph.store import PostgresGraphStore
from constellation.questions.models import Answer, Question, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound, QuestionService

router = APIRouter(prefix="/api/questions", tags=["questions"])


def get_graph_service() -> GraphService:
    """Default wiring from DATABASE_URL. Override with app.dependency_overrides in tests/embedding."""
    url = get_settings().database_url
    if not url:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return GraphService(PostgresGraphStore(url))


def get_question_service(graph: GraphService = Depends(get_graph_service)) -> QuestionService:
    return QuestionService(graph)


class AnswerBody(BaseModel):
    action: Literal["accept", "reject", "edit"]
    value: dict[str, Any] | None = None
    answered_by: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")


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
