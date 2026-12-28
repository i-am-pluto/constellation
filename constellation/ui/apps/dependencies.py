"""The job store the application page reads the latest session from."""

from __future__ import annotations

from constellation.shared.config import get_settings
from constellation.workflows.sessions.jobs import JobStore


def get_app_jobs() -> JobStore | None:
    """Job store for the latest-session block; None when no database is configured. Tests override this."""
    url = get_settings().database_url
    return JobStore(url) if url else None
