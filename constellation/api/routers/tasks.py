"""Task board API. Tasks are created only here (POST /api/tasks); no scheduler creates tasks.

Graph access goes through `get_graph_service` (override in tests with `app.dependency_overrides`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from constellation.board.models import TaskStatus
from constellation.board.service import BoardService, InvalidTransition, StatusConflict, TaskNotFound
from constellation.graph.models import Node
from constellation.graph.service import GraphService, GraphValidationError

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def get_graph_service(request: Request) -> GraphService:
    svc = getattr(request.app.state, "graph_service", None)
    if svc is None:
        url = getattr(getattr(request.app.state, "settings", None), "database_url", None)
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        from constellation.graph.store import PostgresGraphStore

        svc = request.app.state.graph_service = GraphService(PostgresGraphStore(url))
    return svc


def get_board(graph: GraphService = Depends(get_graph_service)) -> BoardService:
    return BoardService(graph)


def get_actor(x_user_id: str = Header(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")) -> str:
    return f"user:{x_user_id}"


class TaskCreate(BaseModel):
    title: str = Field(min_length=1)
    source: str = Field(min_length=1)
    dedupe_key: str = Field(min_length=1)
    linked: list[str] = Field(default_factory=list)  # application / repository node ids
    evidence: str = ""
    tracker_id: str | None = None  # task_tracking connector node id
    external_ref: str | None = None


class TaskMove(BaseModel):
    status: TaskStatus
    expected_status: TaskStatus  # compare-and-set guard
    reason: str | None = None  # required when status == rejected


def _view(n: Node) -> dict[str, Any]:
    return {"id": n.id, **n.props}


@router.post("", status_code=201)
def create_task(body: TaskCreate, response: Response, actor: str = Depends(get_actor),
                board: BoardService = Depends(get_board)) -> dict[str, Any]:
    """201 new task; 200 existing task for the same dedupe_key (rejected keys stay suppressed)."""
    try:
        node, created = board.create(title=body.title, source=body.source, dedupe_key=body.dedupe_key,
                                     linked=body.linked, evidence=body.evidence, tracker_id=body.tracker_id,
                                     external_ref=body.external_ref, actor=actor)
    except (ValueError, GraphValidationError) as e:
        raise HTTPException(422, str(e)) from e
    if not created:
        response.status_code = 200
    return {**_view(node), "created": created}


@router.get("")
def list_tasks(status: TaskStatus | None = None, app: str | None = None,
               board: BoardService = Depends(get_board)) -> list[dict[str, Any]]:
    return [_view(n) for n in board.list(status=status, app=app)]


@router.get("/board")
def get_board_columns(app: str | None = None, board: BoardService = Depends(get_board)) -> dict[str, Any]:
    return {"columns": {k: [_view(n) for n in v] for k, v in board.board(app=app).items()}}


@router.get("/{task_id:path}")
def get_task(task_id: str, board: BoardService = Depends(get_board)) -> dict[str, Any]:
    try:
        return _view(board.get(task_id))
    except TaskNotFound:
        raise HTTPException(404, f"task {task_id!r} not found") from None


@router.patch("/{task_id:path}")
def move_task(task_id: str, body: TaskMove, actor: str = Depends(get_actor),
              board: BoardService = Depends(get_board)) -> dict[str, Any]:
    try:
        return _view(board.move(task_id, to=body.status, expected=body.expected_status,
                                reason=body.reason, actor=actor))
    except TaskNotFound:
        raise HTTPException(404, f"task {task_id!r} not found") from None
    except StatusConflict as e:
        raise HTTPException(409, str(e)) from e
    except InvalidTransition as e:
        raise HTTPException(422, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
