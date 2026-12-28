"""Why a stored agent cannot be run."""

from __future__ import annotations


class AgentNotFound(LookupError):
    pass


class AgentDisabled(RuntimeError):
    pass
