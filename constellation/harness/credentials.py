"""Model access check (T93): which provider layer 2 will use, from variable names and presence only.

Credentials come only from environment variables. Values are never logged, never put in `message` or
repr; the one place they appear is `ModelAccess.sdk_env()`, which is handed straight to
`ClaudeAgentOptions(env=...)`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Provider = Literal["gateway", "claude_login", "anthropic", "bedrock", "vertex"]

DEFAULT_GATEWAY_URL = "https://devex-ai-gateway.ia55.net"
_TRUTHY = {"1", "true", "yes", "on"}

ACCEPTED = (
    "DEVEX_AI_GATEWAY_TOKEN (gateway; URL via CONSTELLATION_GATEWAY_URL)",
    "CONSTELLATION_AUTH_MODE=claude_login plus a readable Claude login file",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_USE_BEDROCK=1 with AWS_REGION and one of AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY, AWS_PROFILE, AWS_BEARER_TOKEN_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX=1 with ANTHROPIC_VERTEX_PROJECT_ID and CLOUD_ML_REGION",
)

_BEDROCK_PASS = ("AWS_REGION", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK")
_VERTEX_PASS = ("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION", "GOOGLE_APPLICATION_CREDENTIALS")


@dataclass(frozen=True)
class ModelAccess:
    ok: bool
    provider: Provider | None
    missing: list[str] = field(default_factory=list)
    message: str = ""
    _env: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    def sdk_env(self) -> dict[str, str]:
        """Exactly the env for ClaudeAgentOptions(env=...). Contains secrets: never log it."""
        return dict(self._env)


def _set(env: Mapping[str, str], name: str) -> bool:
    return bool((env.get(name) or "").strip())


def _login_file(env: Mapping[str, str]) -> bool:
    cands = [env.get("CONSTELLATION_MCP_CREDENTIALS")]
    if env.get("CLAUDE_CONFIG_DIR"):
        cands.append(str(Path(env["CLAUDE_CONFIG_DIR"]) / ".credentials.json"))
    cands.append(str(Path(env.get("HOME") or "~").expanduser() / ".claude" / ".credentials.json"))
    for c in cands:
        if c:
            p = Path(c)
            if p.is_file() and os.access(p, os.R_OK):
                return True
    return False


def model_access(env: Mapping[str, str] | None = None) -> ModelAccess:
    env = os.environ if env is None else env

    if _set(env, "DEVEX_AI_GATEWAY_TOKEN"):
        url = (env.get("CONSTELLATION_GATEWAY_URL") or "").strip() or DEFAULT_GATEWAY_URL
        return ModelAccess(True, "gateway", message="model access: internal AI gateway",
                           _env={"ANTHROPIC_BASE_URL": url, "ANTHROPIC_AUTH_TOKEN": env["DEVEX_AI_GATEWAY_TOKEN"], "ANTHROPIC_API_KEY": ""})

    if (env.get("CONSTELLATION_AUTH_MODE") or "").strip() == "claude_login" and _login_file(env):
        return ModelAccess(True, "claude_login", message="model access: Claude login file", _env={})

    if _set(env, "ANTHROPIC_API_KEY"):
        return ModelAccess(True, "anthropic", message="model access: Anthropic API key",
                           _env={"ANTHROPIC_API_KEY": env["ANTHROPIC_API_KEY"]})

    missing: list[str] = []
    if (env.get("CLAUDE_CODE_USE_BEDROCK") or "").strip().lower() in _TRUTHY:
        has_cred = (_set(env, "AWS_ACCESS_KEY_ID") and _set(env, "AWS_SECRET_ACCESS_KEY")) or _set(env, "AWS_PROFILE") or _set(env, "AWS_BEARER_TOKEN_BEDROCK")
        if not has_cred:
            missing.append("AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY or AWS_PROFILE or AWS_BEARER_TOKEN_BEDROCK")
        if not _set(env, "AWS_REGION"):
            missing.append("AWS_REGION")
        if not missing:
            e = {k: env[k] for k in _BEDROCK_PASS if _set(env, k)}
            return ModelAccess(True, "bedrock", message="model access: Amazon Bedrock", _env={"CLAUDE_CODE_USE_BEDROCK": "1", **e})
        return ModelAccess(False, None, missing, "Bedrock selected but incomplete; missing: " + "; ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")

    if (env.get("CLAUDE_CODE_USE_VERTEX") or "").strip().lower() in _TRUTHY:
        missing = [k for k in ("ANTHROPIC_VERTEX_PROJECT_ID", "CLOUD_ML_REGION") if not _set(env, k)]
        if not missing:
            e = {k: env[k] for k in _VERTEX_PASS if _set(env, k)}
            return ModelAccess(True, "vertex", message="model access: Google Vertex AI", _env={"CLAUDE_CODE_USE_VERTEX": "1", **e})
        return ModelAccess(False, None, missing, "Vertex selected but incomplete; missing: " + ", ".join(missing)
                           + ". Layers 1 and 3 still run without a model.")

    return ModelAccess(False, None, ["DEVEX_AI_GATEWAY_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CONSTELLATION_AUTH_MODE"],
                       "No model access configured. Accepted: " + "; ".join(ACCEPTED)
                       + ". Layers 1 and 3 (graph and scans, no model) still run without it.")
