"""Kanban board page. Columns and allowed moves come from board.models; moves go through BoardService."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import HTMLResponse

from constellation.api.routers.tasks import get_actor, get_board
from constellation.board.models import BOARD_COLUMNS, TRANSITIONS, TaskStatus
from constellation.board.service import BoardService, InvalidTransition, StatusConflict, TaskNotFound
from constellation.graph.models import NodeType

router = APIRouter()


COLUMN_TITLES = {"todo": "Todo", "approved": "Approved", "in_progress": "In progress", "mr_raised": "MR raised",
                 "testing": "Testing", "merged": "Merged", "uat": "UAT", "prod": "Prod", "rejected": "Rejected"}
MOVE_VERBS = {"approved": "Approve", "rejected": "Reject", "in_progress": "Start work", "mr_raised": "MR raised",
              "testing": "Testing", "merged": "Merged", "uat": "To UAT", "prod": "To prod", "todo": "Todo"}


def _move_label(frm: TaskStatus, to: TaskStatus) -> str:
    """Button text for a move: an action for forward moves, 'Back to X' for backward ones."""
    order = list(BOARD_COLUMNS)
    if to != TaskStatus.REJECTED and order.index(to) < order.index(frm):
        return f"Back to {COLUMN_TITLES[to.value].lower()}"
    return MOVE_VERBS[to.value]


def _age(ts: datetime | None) -> str:
    if ts is None:
        return ""
    secs = max(0, int((datetime.now(timezone.utc) - (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc))).total_seconds()))
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{secs // size}{unit}"
    return "now"


def _context(board: BoardService, app: str | None, error: str | None = None) -> dict[str, Any]:
    cols = board.board(app=app or None)
    names = {n.id: n.name for n in board.graph.list_nodes(type=NodeType.APPLICATION, limit=5000)}
    columns = [{"status": s.value, "title": COLUMN_TITLES[s.value],
                "tasks": [{"id": n.id, **n.props, "chip_source": n.source, "age": _age(n.last_verified_at),
                           "app_name": names.get(n.props.get("application_id"), "")} for n in cols.get(s.value, [])],
                "moves": [{"to": t.value, "label": _move_label(s, t)} for t in BOARD_COLUMNS if t in TRANSITIONS[s]]} for s in BOARD_COLUMNS]
    apps = sorted(((n.id, n.name) for n in board.graph.list_nodes(type=NodeType.APPLICATION, limit=5000)
                   if not n.tombstoned), key=lambda a: a[1])
    total = sum(len(c["tasks"]) for c in columns)
    return {"columns": columns, "apps": apps, "selected_app": app or "", "error": error, "total": total,
            "active": "/board"}


@router.get("/board", response_class=HTMLResponse)
def board_page(request: Request, app: str | None = None, board: BoardService = Depends(get_board)) -> HTMLResponse:
    try:
        ctx = _context(board, app)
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
        ctx = _context(board, app, error)
    except Exception:  # noqa: BLE001 - never leave the board half-updated without saying so
        return request.app.state.templates.TemplateResponse(
            request, "board/_columns.html", {"columns": [], "total": 1, "error": "Could not reload the board. Reload the page to retry.",
                                              "selected_app": app or "", "load_failed": True}, status_code=503)
    return request.app.state.templates.TemplateResponse(request, "board/_columns.html", ctx)
