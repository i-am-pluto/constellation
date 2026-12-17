"""Chat page: chat list, transcript (SSE), message box and graph pane. All data comes from /api/chat and /api/sessions."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/chat", response_class=HTMLResponse)
def chat_page(request: Request, chat: str | None = None) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, "chat/chat.html",
                                                        {"chat": chat or "", "active": "/chat"})
