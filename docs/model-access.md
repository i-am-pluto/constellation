# Model access

Layer 2 (`ClaudeSDKRuntime`) needs a model. `constellation.harness.credentials.model_access()` picks a provider from variable names and presence only (values are never printed) and `.sdk_env()` returns exactly the env for `ClaudeAgentOptions(env=...)`. Credentials come only from environment variables. Layers 1 and 3 (graph, scans) run without any of this.

## Order and how to set each

1. Gateway: `DEVEX_AI_GATEWAY_TOKEN` (URL `CONSTELLATION_GATEWAY_URL`, default `https://devex-ai-gateway.ia55.net`). Env passed: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY=""`.
2. Claude login: `CONSTELLATION_AUTH_MODE=claude_login` and a readable login file (`CONSTELLATION_MCP_CREDENTIALS`, `$CLAUDE_CONFIG_DIR/.credentials.json` or `~/.claude/.credentials.json`). Env passed: empty.
3. `ANTHROPIC_API_KEY`.
4. Bedrock: `CLAUDE_CODE_USE_BEDROCK=1`, `AWS_REGION`, and one of `AWS_ACCESS_KEY_ID`+`AWS_SECRET_ACCESS_KEY`, `AWS_PROFILE`, `AWS_BEARER_TOKEN_BEDROCK`.
5. Vertex: `CLAUDE_CODE_USE_VERTEX=1`, `ANTHROPIC_VERTEX_PROJECT_ID`, `CLOUD_ML_REGION` (Google credentials via `GOOGLE_APPLICATION_CREDENTIALS` or ADC; not checked).

Compose passes through the gateway, key, `CONSTELLATION_AUTH_MODE`, `CLAUDE_CODE_USE_BEDROCK`, `AWS_REGION`, `AWS_PROFILE` variables. Other AWS and Vertex variables are not in compose yet.

## Verified

Scratch venv `/tmp/t93sdk`, `pip install claude-agent-sdk` gave 0.2.198, bundled CLI 2.1.351.
- The wheel bundles the CLI: `claude_agent_sdk/_bundled/claude` (about 317 MB executable, `claude --version` runs). The Docker image needs no separate Claude CLI install (T114/Dockerfile owner to confirm the image is not a musl/other-arch mismatch).
- `ClaudeAgentOptions.env` passes through: `subprocess_cli.py` builds `process_env = {**os.environ (minus CLAUDECODE), CLAUDE_CODE_ENTRYPOINT: sdk-py, **options.env, CLAUDE_AGENT_SDK_VERSION}`. So `env` overrides inherited values, and inherited container env also reaches the CLI (an empty `ANTHROPIC_API_KEY` in `env` is how gateway mode blanks a key).
- `claude --help` text: "Amazon Bedrock: set CLAUDE_CODE_USE_BEDROCK=1 with AWS credentials" and "Google Vertex AI: set CLAUDE_CODE_USE_VERTEX=1 with Google Cloud credentials". Binary strings also contain `AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION`, `ANTHROPIC_VERTEX_PROJECT_ID`, and the message "No Vertex region is set ... set CLOUD_ML_REGION instead".
- `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` are recognised by the CLI (strings present), matching the Chotu gateway approach.

## Not verified

- No model was called: no gateway, Anthropic, Bedrock or Vertex request was made. T114 does the live gateway check.
- Claude login in the container: compose mounts only the single file at `/run/claude/.credentials.json`, but the CLI reads `~/.claude/.credentials.json` (or `$CLAUDE_CONFIG_DIR`). Not tested whether it works there; `CLAUDE_CONFIG_DIR=/run/claude` would likely fail since the mount is read-only and the CLI writes state. The check only confirms a file is readable. Treat `claude_login` as unproven in the container.
- Bedrock requirement set (region plus credential source) and Vertex project/region come from the CLI text and spec, not from a live call. `AWS_DEFAULT_REGION` is deliberately not accepted.
- Actual docs pages at code.claude.com were not fetched.
