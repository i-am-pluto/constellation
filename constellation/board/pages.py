"""Kanban board page. Columns and allowed moves come from board.transitions; moves go through BoardService."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import HTMLResponse

from constellation.board.dependencies import get_actor, get_board
from constellation.board.exceptions import InvalidTransition, StatusConflict, TaskNotFound
from constellation.board.models import TaskStatus
from constellation.board.page_context import board_context
from constellation.board.service import BoardService

router = APIRouter()


@router.get("/board", response_class=HTMLResponse)
def board_page(request: Request, app: str | None = None, board: BoardService = Depends(get_board)) -> HTMLResponse:
    try:
        ctx = board_context(board, app)
    except Exception:  # noqa: BLE001 - page must render an error state, not a stack trace
        return request.app.state.templates.TemplateResponse(
            request, "board/board.html", {"load_failed": True, "apps": [], "selected_app": app or "", "active": "/board"},
            status_code=503)
    return request.app.state.templates.TemplateResponse(request, "board/board.html", ctx)


@router.post("/board/move", response_class=HTMLResponse)
def board_move(request: Request, task_id: str, to: TaskStatus, expected: TaskStatus,
               app: str | None = Query(default=None), hx_prompt: str | None = Header(default=None),
               actor: str = Depends(get_actor), board: BoardService = Depends(get_board)) -> HTMLResponse:
    """Returns the refreshed board fragment; errors (stale, disallowed, missing reason) show as a message."""
    error = None
    try:
        board.move(task_id, to=to, expected=expected, reason=hx_prompt, actor=actor)
    except TaskNotFound:
        error = "Task not found."
    except StatusConflict as e:
        error = f"Task was moved by someone else; board refreshed. ({e})"
    except (InvalidTransition, ValueError) as e:
        error = str(e)
    try:
        ctx = board_context(board, app, error)
    except Exception:  # noqa: BLE001 - never leave the board half-updated without saying so
        return request.app.state.templates.TemplateResponse(
            request, "board/_columns.html", {"columns": [], "total": 1, "error": "Could not reload the board. Reload the page to retry.",
                                              "selected_app": app or "", "load_failed": True}, status_code=503)
    return request.app.state.templates.TemplateResponse(request, "board/_columns.html", ctx)
