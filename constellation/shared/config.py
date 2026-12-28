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


LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "::1"]


def allowed_hosts() -> list[str]:
    """Host names the app answers to (`CONSTELLATION_ALLOWED_HOSTS`, comma separated; `*` means any host).
    Unset means loopback names only, so a DNS-rebinding page cannot talk to it; add the tailnet or public name
    when the app is reachable under one."""
    hosts = [h.strip() for h in os.environ.get("CONSTELLATION_ALLOWED_HOSTS", "").split(",") if h.strip()]
    return hosts or LOOPBACK_HOSTS


def data_dir() -> Path:
    """Where Constellation keeps files it owns, such as vendor plugin copies (`CONSTELLATION_DATA_DIR`)."""
    return Path(os.environ.get("CONSTELLATION_DATA_DIR") or "data").resolve()


def is_server_secret(name: str) -> bool:
    """Settings only this server may see: its own CONSTELLATION_* settings (the encryption key among them) and
    the database URL. Child processes (the claude CLI, vendor servers, plugin hooks) never get them."""
    return name.startswith("CONSTELLATION_") or name == "DATABASE_URL"


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """This process's environment without the server's secrets, plus `extra`."""
    return {**{k: v for k, v in os.environ.items() if not is_server_secret(k)}, **(extra or {})}
