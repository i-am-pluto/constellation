"""Runtime configuration from the environment. Secrets are never defaulted or logged."""

from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    database_url: str | None = field(default_factory=lambda: os.environ.get("DATABASE_URL"))
    backstage_repo_root: str | None = field(default_factory=lambda: os.environ.get("CONSTELLATION_BACKSTAGE_ROOT"))
    host: str = field(default_factory=lambda: os.environ.get("CONSTELLATION_HOST", "127.0.0.1"))  # loopback unless asked
    port: int = field(default_factory=lambda: int(os.environ.get("CONSTELLATION_PORT", "8000")))


def get_settings() -> Settings:
    return Settings()


def org_email_domains() -> set[str]:
    """Email domains that belong to your organisation (`CONSTELLATION_ORG_EMAIL_DOMAINS`, comma separated).

    Owners listed by an address in these domains become people in the graph, and these addresses are not
    redacted. Empty (the default) means every address counts as an owner and every address is redacted.
    """
    raw = os.environ.get("CONSTELLATION_ORG_EMAIL_DOMAINS", "")
    return {d.strip().lower() for d in raw.split(",") if d.strip()}


def allowed_hosts() -> list[str]:
    """Host names the app answers to (`CONSTELLATION_ALLOWED_HOSTS`, comma separated); empty means any host.
    Set it whenever the app is reachable beyond loopback, so a DNS-rebinding page cannot talk to it."""
    raw = os.environ.get("CONSTELLATION_ALLOWED_HOSTS", "")
    return [h.strip() for h in raw.split(",") if h.strip()]


def data_dir() -> Path:
    """Where Constellation keeps files it owns, such as vendor plugin copies (`CONSTELLATION_DATA_DIR`)."""
    return Path(os.environ.get("CONSTELLATION_DATA_DIR") or "data").resolve()
