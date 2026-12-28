"""The harness runtime the app was built with."""

from __future__ import annotations

from fastapi import HTTPException, Request

from constellation.harness.runtime.ports import HarnessRuntime


def get_harness_runtime(request: Request) -> HarnessRuntime:
    """The runtime the app was built with (`CONSTELLATION_HARNESS`), or 503 when no app supplied one."""
    runtime = getattr(request.app.state, "harness_runtime", None)
    if runtime is None:
        raise HTTPException(503, "no harness runtime configured")
    return runtime
