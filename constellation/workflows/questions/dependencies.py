"""The app's QuestionService, on the app's graph."""

from __future__ import annotations

from fastapi import Depends, Request

from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService
from constellation.workflows.questions.service import QuestionService


def get_question_service(request: Request, graph: GraphService = Depends(get_graph_service)) -> QuestionService:
    shared = getattr(request.app.state, "questions", None)
    if shared is not None and shared.graph is graph:
        return shared
    return QuestionService(graph)
