"""The error body of the sessions and onboarding routes: {code, message}."""

from __future__ import annotations

from fastapi import HTTPException


def coded_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})
