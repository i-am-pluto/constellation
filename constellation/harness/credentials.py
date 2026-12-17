"""Model access for the claude-sdk harness mode: which provider to use, from variable names only.

Credentials come only from environment variables. Their values are never logged and never put in
`message` or `repr`; the one place they appear is `ModelAccess.sdk_env()`, which is handed straight to
`ClaudeAgentOptions(env=...)`. (The claude-code mode does not use this: it relies on the CLI's own login.)

Providers, in the order they are tried:
1. a gateway: `ANTHROPIC_BASE_URL` plus `ANTHROPIC_AUTH_TOKEN` (any Anthropic-compatible proxy)
2. `ANTHROPIC_API_KEY`
3. Amazon Bedrock: `CLAUDE_CODE_USE_BEDROCK=1`, `AWS_REGION` and one AWS credential source
4. Google Vertex AI: `CLAUDE_CODE_USE_VERTEX=1`, `ANTHROPIC_VERTEX_PROJECT_ID`, `CLOUD_ML_REGION`
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

Provider = Literal["gateway", "anthropic", "bedrock", "vertex"]

TRUTHY = {"1", "true", "yes", "on"}

ACCEPTED = (
    "ANTHROPIC_BASE_URL with ANTHROPIC_AUTH_TOKEN (a gateway)",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_USE_BEDROCK=1 with AWS_REGION and one of AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY, AWS_PROFILE, "
    "AWS_BEARER_TOKEN_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX=1 with ANTHROPIC_VERTEX_PROJECT_ID and CLOUD_ML_REGION",
)

BEDROCK_PASSTHROUGH = ("AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE",
                       "AWS_BEARER_TOKEN_BEDROCK")
VERTEX_PASSTHROUGH = ("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION", "GOOGLE_APPLICATION_CREDENTIALS")


@dataclass(frozen=True)
class ModelAccess:
    """The outcome of the check: whether a model can be reached, through which provider, and what is missing."""

    ok: bool
    provider: Provider | None
    missing: list[str] = field(default_factory=list)
    message: str = ""
    _env: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    def sdk_env(self) -> dict[str, str]:
        """Exactly the env for ClaudeAgentOptions(env=...). Contains secrets: never log it."""
        return dict(self._env)


def is_set(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def model_access(env: Mapping[str, str] | None = None) -> ModelAccess:
    """Pick the first provider whose variables are all present (see the module docstring for the order)."""
    env = os.environ if env is None else env

    if is_set(env, "ANTHROPIC_BASE_URL") and is_set(env, "ANTHROPIC_AUTH_TOKEN"):
        # An empty API key stops an inherited key from overriding the gateway token.
        return ModelAccess(True, "gateway", message="model access: gateway at ANTHROPIC_BASE_URL",
                           _env={"ANTHROPIC_BASE_URL": env["ANTHROPIC_BASE_URL"],
                                 "ANTHROPIC_AUTH_TOKEN": env["ANTHROPIC_AUTH_TOKEN"], "ANTHROPIC_API_KEY": ""})

    if is_set(env, "ANTHROPIC_API_KEY"):
        return ModelAccess(True, "anthropic", message="model access: Anthropic API key",
                           _env={"ANTHROPIC_API_KEY": env["ANTHROPIC_API_KEY"]})

    missing: list[str] = []
    if (env.get("CLAUDE_CODE_USE_BEDROCK") or "").strip().lower() in TRUTHY:
        has_cred = (is_set(env, "AWS_ACCESS_KEY_ID") and is_set(env, "AWS_SECRET_ACCESS_KEY")) or is_set(env, "AWS_PROFILE") or is_set(env, "AWS_BEARER_TOKEN_BEDROCK")
        if not has_cred:
            missing.append("AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY or AWS_PROFILE or AWS_BEARER_TOKEN_BEDROCK")
        if not is_set(env, "AWS_REGION"):
            missing.append("AWS_REGION")
        if not missing:
            e = {k: env[k] for k in BEDROCK_PASSTHROUGH if is_set(env, k)}
            return ModelAccess(True, "bedrock", message="model access: Amazon Bedrock", _env={"CLAUDE_CODE_USE_BEDROCK": "1", **e})
        return ModelAccess(False, None, missing, "Bedrock selected but incomplete; missing: " + "; ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")

    if (env.get("CLAUDE_CODE_USE_VERTEX") or "").strip().lower() in TRUTHY:
        missing = [k for k in ("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION") if not is_set(env, k)]
        if not missing:
            e = {k: env[k] for k in VERTEX_PASSTHROUGH if is_set(env, k)}
            return ModelAccess(True, "vertex", message="model access: Google Vertex AI", _env={"CLAUDE_CODE_USE_VERTEX": "1", **e})
        return ModelAccess(False, None, missing, "Vertex selected but incomplete; missing: " + ", ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")

    return ModelAccess(False, None, ["ANTHROPIC_BASE_URL+ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK",
                                     "CLAUDE_CODE_USE_VERTEX"],
                       "No model access configured. Accepted: " + "; ".join(ACCEPTED)
                       + ". Layers 1 and 3 (graph and scans, no model) still run without it.")
