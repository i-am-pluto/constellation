"""What the board templates show: columns, cards and the moves a card offers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from constellation.board.models import BOARD_COLUMNS, TaskStatus
from constellation.board.service import BoardService
from constellation.board.transitions import TRANSITIONS
from constellation.graph.model.models import NodeType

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


def board_context(board: BoardService, app: str | None, error: str | None = None) -> dict[str, Any]:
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
