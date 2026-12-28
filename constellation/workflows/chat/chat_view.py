"""A chat as the API returns it: title, open questions and last line."""

from __future__ import annotations

from typing import Any

from constellation.workflows.chat.runner import UNTITLED, title_from
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.session_view import session_view


def chat_view(jobs: JobStore, events: Any, questions: QuestionService, chat_id: str) -> dict[str, Any]:
    view = session_view(jobs, events, questions, chat_id)
    view["title"] = chat_title(events, chat_id, view["params"].get("title", ""))
    view["application_id"] = view["subject_id"]
    view["open_questions"] = view["questions"]
    return view


def chat_title(events: Any, chat_id: str, stored: str) -> str:
    """Chats from before titles were set are named by their first message."""
    if stored != UNTITLED:
        return stored
    first = next((e for e in events.list_after(chat_id, 0, limit=10) if e.type.value == "user_message"), None)
    return title_from(first.payload["text"]) if first else UNTITLED


def chat_preview(events: Any, chat_id: str) -> str | None:
    last = events.last_seq(chat_id)
    for ev in reversed(events.list_after(chat_id, max(0, last - 40))):
        if ev.type.value in ("message", "user_message"):
            return ev.payload["text"][:140]
    return None
