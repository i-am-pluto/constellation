"""Who is calling a tool: each agent run gets a short-lived token that maps to its RunContext.

The harness receives the token inside the MCP config of the run (an Authorization header), so every tool
call says which chat or onboarding job it belongs to. That is how a proposal lands in the right chat, and how
only onboarding runs get to record model facts.
"""

from __future__ import annotations

import secrets
import threading
import time

from pydantic import BaseModel


class RunContext(BaseModel):
    run_id: str
    chat_id: str | None = None  # set for chat turns: proposals go to this chat
    job_id: str | None = None  # set for onboarding runs
    loop_id: str | None = None  # set for scheduled runs: nobody is there, so nothing gets started
    application_id: str | None = None  # the application the run is about, if any
    repo_root: str | None = None  # onboarding: the checkout the agent may read files from
    may_write_model_facts: bool = False  # onboarding may record facts (as model facts); chat only proposes
    model_id: str = "claude"  # appears in the source of recorded facts: model:<model_id>:<how>


class RunTokens:
    """In-memory token store. Tokens die with the process, which is fine: runs die with it too."""

    def __init__(self) -> None:
        self._tokens: dict[str, tuple[RunContext, float]] = {}
        self._lock = threading.Lock()

    def issue(self, context: RunContext, ttl_s: int = 3600) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._drop_expired()
            self._tokens[token] = (context, time.monotonic() + ttl_s)
        return token

    def resolve(self, token: str) -> RunContext | None:
        with self._lock:
            found = self._tokens.get(token)
            if found is None or found[1] < time.monotonic():
                return None
            return found[0]

    def revoke(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(token, None)

    def _drop_expired(self) -> None:
        now = time.monotonic()
        for token in [t for t, (_ctx, expiry) in self._tokens.items() if expiry < now]:
            del self._tokens[token]
