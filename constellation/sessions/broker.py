"""In-process broker holding the futures that ask_user awaits. See constellation/sessions/ports.py."""

from __future__ import annotations

import asyncio
import threading

from constellation.sessions.models import AskAnswer


class SessionBroker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._futures: dict[str, asyncio.Future[AskAnswer]] = {}
        self._early: dict[str, AskAnswer] = {}  # answers that arrived before register()

    def register(self, question_id: str) -> "asyncio.Future[AskAnswer]":
        """Call from the running event loop; the caller awaits the returned future."""
        fut = asyncio.get_running_loop().create_future()
        with self._lock:
            early = self._early.pop(question_id, None)
            if early is not None:
                fut.set_result(early)
            else:
                self._futures[question_id] = fut
        return fut

    def resolve(self, question_id: str, answer: AskAnswer) -> bool:
        """True if a pending future was completed. An unknown id returns False but the answer is
        remembered so a later register() returns an already-done future."""
        with self._lock:
            fut = self._futures.pop(question_id, None)
            if fut is None or fut.done():
                self._early[question_id] = answer
                return False
        fut.get_loop().call_soon_threadsafe(_set_if_open, fut, answer)
        return True

    def pending(self, job_id: str | None = None) -> list[str]:
        prefix = f"ask:{job_id}:" if job_id is not None else None
        with self._lock:
            for q in [q for q, f in self._futures.items() if f.done()]:  # cancelled waiters
                del self._futures[q]
            return [q for q in self._futures if prefix is None or q.startswith(prefix)]


def _set_if_open(fut: "asyncio.Future[AskAnswer]", answer: AskAnswer) -> None:
    if not fut.done():
        fut.set_result(answer)
