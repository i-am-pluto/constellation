from datetime import datetime, timezone

from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.board import dependencies as board_dependencies
from constellation.board.models import BOARD_COLUMNS, TaskStatus
from constellation.board.transitions import TRANSITIONS
from constellation.board.service import BoardService
from constellation.board.exceptions import InvalidTransition, StatusConflict, TaskNotFound
from constellation.graph.model.models import Node


def N(i, **props):
    return Node(id=i, type=i.split(":")[0], name=i.split(":")[1], confidence=0.9, source="scanner:t", props=props,
                last_verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc))


class FakeGraph:
    def __init__(self, nodes):
        self.nodes = nodes

    def list_nodes(self, *, type=None, min_conf=0.0, limit=1000, offset=0):
        return [n for n in self.nodes if type is None or n.type == type]


class FakeBoard(BoardService):
    def __init__(self, nodes):
        super().__init__(FakeGraph(nodes))
        self.moves = []

    def move(self, tid, *, to, expected, reason=None, actor):
        task = next((n for n in self.graph.nodes if n.id == tid), None)
        if task is None:
            raise TaskNotFound(tid)
        cur = TaskStatus(task.props["status"])
        if cur != expected:
            raise StatusConflict(expected.value, cur.value)
        if to not in TRANSITIONS[cur]:
            raise InvalidTransition(f"cannot move {cur.value} -> {to.value}")
        if to == TaskStatus.REJECTED and not (reason and reason.strip()):
            raise ValueError("rejecting a task requires a reason")
        task.props["status"] = to.value
        self.moves.append((tid, to.value, reason))
        return task


NODES = [N("application:pay"), N("application:ledger"),
         N("task:a", title="Fix pay bug", status="todo", application_id="application:pay"),
         N("task:b", title="Ledger thing", status="approved", application_id="application:ledger"),
         N("task:c", title="Done thing", status="prod", application_id="application:pay")]


def setup():
    board = FakeBoard([n.model_copy(deep=True) for n in NODES])
    app = create_app()
    app.dependency_overrides[board_dependencies.get_board] = lambda: board
    return TestClient(app), board


def test_columns_and_cards():
    c, _ = setup()
    r = c.get("/board")
    assert r.status_code == 200
    for s in BOARD_COLUMNS:
        assert f'data-status="{s.value}"' in r.text
    assert "Fix pay bug" in r.text and "Ledger thing" in r.text
    assert 'href="/board"' in r.text


def test_buttons_only_allowed_transitions():
    c, _ = setup()
    html = c.get("/board").text
    card = html.split('data-task="task:a"')[1].split('data-task="task:b"')[0]
    assert "to=approved" in card and "to=rejected" in card
    assert "to=prod" not in card and "to=merged" not in card
    assert "expected=todo" in card
    assert 'hx-prompt' in card.split("to=rejected")[1]
    prod_card = html.split('data-task="task:c"')[1].split("</section>")[0]  # no moves out of prod
    assert "<button" not in prod_card


def test_filter_by_application():
    c, _ = setup()
    html = c.get("/board", params={"app": "application:pay"}).text
    assert "Fix pay bug" in html and "Ledger thing" not in html
    assert '<option value="application:pay" selected>' in html


def test_move_ok_and_stale_and_invalid():
    c, board = setup()
    r = c.post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    assert r.status_code == 200 and board.moves == [("task:a", "approved", None)]
    r = c.post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    assert "moved by someone else" in r.text
    r = c.post("/board/move", params={"task_id": "task:a", "to": "prod", "expected": "approved"})
    assert "cannot move" in r.text and len(board.moves) == 1


def test_reject_needs_reason():
    c, board = setup()
    r = c.post("/board/move", params={"task_id": "task:a", "to": "rejected", "expected": "todo"})
    assert "requires a reason" in r.text and not board.moves
    c.post("/board/move", params={"task_id": "task:a", "to": "rejected", "expected": "todo"},
           headers={"HX-Prompt": "duplicate"})
    assert board.moves == [("task:a", "rejected", "duplicate")]


def test_card_shows_title_source_app_and_age():
    c, _ = setup()
    card = c.get("/board").text.split('data-task="task:a"')[1].split('data-task="task:b"')[0]
    assert "Fix pay bug" in card and 'class="chip-scanner"' in card and "scanner:t" in card
    assert ">pay</span>" in card
    assert 'title="last updated"' in card


def test_empty_board_explains_how_tasks_arrive():
    board = FakeBoard([N("application:pay")])
    app = create_app()
    app.dependency_overrides[board_dependencies.get_board] = lambda: board
    html = TestClient(app).get("/board").text
    assert "state-empty" in html
    assert "Tasks are created through the API or by an agent you run; nothing is created on a timer." in html
    assert "state-empty" not in c_html_with_tasks()


def c_html_with_tasks():
    return setup()[0].get("/board").text


def test_rejected_column_collapsed_by_default():
    html = setup()[0].get("/board").text
    rej = html.split('data-status="rejected"')[1]
    assert "<details>" in rej and "<details open" not in rej


def test_conflict_shown_inline_as_error_state():
    c, board = setup()
    c.post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    r = c.post("/board/move", params={"task_id": "task:a", "to": "approved", "expected": "todo"})
    assert r.status_code == 200
    assert 'class="state state-error"' in r.text and 'role="alert"' in r.text
    assert "Task was moved by someone else; board refreshed." in r.text
    assert 'data-task="task:a"' in r.text  # board re-rendered with the current state
    assert len(board.moves) == 1


def test_load_failure_renders_error_state():
    class Broken(FakeBoard):
        def board(self, *, app=None):
            raise RuntimeError("db down")
    app = create_app()
    app.dependency_overrides[board_dependencies.get_board] = lambda: Broken([])
    r = TestClient(app).get("/board")
    assert r.status_code == 503 and "Could not load the board" in r.text and "state-error" in r.text
