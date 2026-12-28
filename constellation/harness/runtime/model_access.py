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

from constellation.harness.runtime.models import ModelAccess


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


def is_set(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def _gateway(env: Mapping[str, str]) -> ModelAccess | None:
    if not (is_set(env, "ANTHROPIC_BASE_URL") and is_set(env, "ANTHROPIC_AUTH_TOKEN")):
        return None
    # An empty API key stops an inherited key from overriding the gateway token.
    return ModelAccess(True, "gateway", message="model access: gateway at ANTHROPIC_BASE_URL",
                       _env={"ANTHROPIC_BASE_URL": env["ANTHROPIC_BASE_URL"],
                             "ANTHROPIC_AUTH_TOKEN": env["ANTHROPIC_AUTH_TOKEN"], "ANTHROPIC_API_KEY": ""})


def _api_key(env: Mapping[str, str]) -> ModelAccess | None:
    if not is_set(env, "ANTHROPIC_API_KEY"):
        return None
    return ModelAccess(True, "anthropic", message="model access: Anthropic API key",
                       _env={"ANTHROPIC_API_KEY": env["ANTHROPIC_API_KEY"]})


def _bedrock(env: Mapping[str, str]) -> ModelAccess | None:
    if (env.get("CLAUDE_CODE_USE_BEDROCK") or "").strip().lower() not in TRUTHY:
        return None
    missing: list[str] = []
    has_cred = ((is_set(env, "AWS_ACCESS_KEY_ID") and is_set(env, "AWS_SECRET_ACCESS_KEY"))
                or is_set(env, "AWS_PROFILE") or is_set(env, "AWS_BEARER_TOKEN_BEDROCK"))
    if not has_cred:
        missing.append("AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY or AWS_PROFILE or AWS_BEARER_TOKEN_BEDROCK")
    if not is_set(env, "AWS_REGION"):
        missing.append("AWS_REGION")
    if missing:
        return ModelAccess(False, None, missing, "Bedrock selected but incomplete; missing: " + "; ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")
    passed = {k: env[k] for k in BEDROCK_PASSTHROUGH if is_set(env, k)}
    return ModelAccess(True, "bedrock", message="model access: Amazon Bedrock",
                       _env={"CLAUDE_CODE_USE_BEDROCK": "1", **passed})


def _vertex(env: Mapping[str, str]) -> ModelAccess | None:
    if (env.get("CLAUDE_CODE_USE_VERTEX") or "").strip().lower() not in TRUTHY:
        return None
    missing = [k for k in ("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION") if not is_set(env, k)]
    if missing:
        return ModelAccess(False, None, missing, "Vertex selected but incomplete; missing: " + ", ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")
    passed = {k: env[k] for k in VERTEX_PASSTHROUGH if is_set(env, k)}
    return ModelAccess(True, "vertex", message="model access: Google Vertex AI",
                       _env={"CLAUDE_CODE_USE_VERTEX": "1", **passed})


def _unconfigured() -> ModelAccess:
    return ModelAccess(False, None, ["ANTHROPIC_BASE_URL+ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY",
                                     "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"],
                       "No model access configured. Accepted: " + "; ".join(ACCEPTED)
                       + ". Layers 1 and 3 (graph and scans, no model) still run without it.")


def model_access(env: Mapping[str, str] | None = None) -> ModelAccess:
    """Pick the first provider whose variables are all present (see the module docstring for the order)."""
    env = os.environ if env is None else env
    for provider in (_gateway, _api_key, _bedrock, _vertex):
        if (access := provider(env)) is not None:
            return access
    return _unconfigured()
