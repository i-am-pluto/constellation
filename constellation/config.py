"""Runtime configuration from the environment. Secrets are never defaulted or logged."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    database_url: str | None = field(default_factory=lambda: os.environ.get("DATABASE_URL"))
    backstage_repo_root: str | None = field(default_factory=lambda: os.environ.get("CONSTELLATION_BACKSTAGE_ROOT"))
    host: str = field(default_factory=lambda: os.environ.get("CONSTELLATION_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.environ.get("CONSTELLATION_PORT", "8000")))


def get_settings() -> Settings:
    return Settings()
