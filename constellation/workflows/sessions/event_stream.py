"""The server-sent event stream of one job or chat."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from fastapi import Request

from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import TERMINAL_STATES, JobStatus

HEARTBEAT_SECONDS = 15.0  # tests shorten these module constants

POLL_SECONDS = 0.5

END_GRACE_SECONDS = 2.0  # wait this long for the final `state` event after the job row reached an end state

END_STATES = {s.value for s in TERMINAL_STATES} | {JobStatus.INTERRUPTED.value}


def sse_frame(ev: Any) -> str:
    data = json.dumps(ev.model_dump(mode="json"), separators=(",", ":"))
    return f"id: {ev.seq}\nevent: {ev.type.value}\ndata: {data}\n\n"


def parse_after(request: Request, after: int | None) -> int:
    if after is not None:
        return max(after, 0)
    raw = request.headers.get("last-event-id", "").strip()
    return int(raw) if raw.isdigit() else 0


async def stream_events(request: Request, jobs: JobStore, events: Any, job_id: str, after: int) -> AsyncIterator[str]:
    cursor, last_write, end_since = after, time.monotonic(), None
    last_state: str | None = None
    while True:
        if await request.is_disconnected():
            return
        job = await asyncio.to_thread(jobs.get, job_id)
        status = job.status if job is not None else None
        chat = job is not None and job.kind == "chat"  # a chat is never terminal: no `end`, the client keeps the stream
        rows = await asyncio.to_thread(events.list_after, job_id, cursor)  # read after status: nothing is missed
        for ev in rows:
            yield sse_frame(ev)
            cursor, last_write = ev.seq, time.monotonic()
            if ev.type.value == "state":
                last_state = ev.payload.get("status")
        if rows:
            continue
        if not chat and (status is None or status in END_STATES):
            end_since = end_since or time.monotonic()
            if _stream_is_over(status, last_state, end_since):
                yield "event: end\ndata: {}\n\n"
                return
        else:
            end_since = None
        if time.monotonic() - last_write >= HEARTBEAT_SECONDS:
            yield ": hb\n\n"
            last_write = time.monotonic()
        await asyncio.sleep(POLL_SECONDS)


def _stream_is_over(status: str | None, last_state: str | None, end_since: float) -> bool:
    """The status row changes just before its `state` event is appended: give that event a moment."""
    return status is None or last_state == status or time.monotonic() - end_since >= END_GRACE_SECONDS
