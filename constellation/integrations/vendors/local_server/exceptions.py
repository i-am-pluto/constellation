"""Why a local tool call fails."""

from __future__ import annotations


class DockerError(RuntimeError):
    pass


class GitLabError(RuntimeError):
    pass


class KubectlError(RuntimeError):
    pass


class ReadOnlyViolation(ValueError):
    pass


class WebhookError(Exception):
    pass
