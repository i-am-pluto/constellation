"""Task board API. Tasks are created only here (POST /api/tasks); no scheduler creates tasks."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from constellation.board.dependencies import get_actor, get_board
from constellation.board.exceptions import InvalidTransition, StatusConflict, TaskNotFound
from constellation.board.models import TaskStatus
from constellation.board.schemas import TaskCreate, TaskMove
from constellation.board.service import BoardService
from constellation.graph.model.exceptions import GraphValidationError
from constellation.graph.model.models import Node

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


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
