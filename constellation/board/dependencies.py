"""What board routes and pages depend on: the board and who is acting."""

from __future__ import annotations

from fastapi import Depends, Header

from constellation.board.service import BoardService
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService


def get_board(graph: GraphService = Depends(get_graph_service)) -> BoardService:
    return BoardService(graph)


def get_actor(x_user_id: str = Header(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")) -> str:
    return f"user:{x_user_id}"
