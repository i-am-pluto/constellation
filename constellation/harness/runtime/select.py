"""Picks the harness runtime from CONSTELLATION_HARNESS (claude-code, the default, or claude-sdk).

`python -m constellation.harness.runtime.select --smoke` runs one tiny prompt through the selected runtime and prints
`ok <session id>`, a quick way to check the model login on a machine.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping

from constellation.harness.runtime.ports import HarnessRuntime
from constellation.harness.runtime.models import RunRequest
from constellation.harness.runtime.claude_code import ClaudeCodeRuntime
from constellation.harness.runtime.claude_sdk import ClaudeSDKRuntime
from constellation.harness.runtime.model_access import model_access

MODES = ("claude-code", "claude-sdk")


def runtime_from_env(env: Mapping[str, str] | None = None) -> HarnessRuntime:
    env = os.environ if env is None else env
    mode = (env.get("CONSTELLATION_HARNESS") or "claude-code").strip()
    if mode == "claude-code":
        return ClaudeCodeRuntime(binary=env.get("CONSTELLATION_CLAUDE_BIN") or None)
    if mode == "claude-sdk":
        return ClaudeSDKRuntime(access=lambda: model_access(env))
    raise ValueError(f"CONSTELLATION_HARNESS must be claude-code or claude-sdk, got {mode!r}")


def smoke() -> int:
    runtime = runtime_from_env()
    result = asyncio.run(runtime.run(RunRequest(system_prompt="Reply with exactly: ok", prompt="ping",
                                                model="haiku", max_turns=1)))
    if not result.ok:
        print(f"failed ({runtime.name}): {result.error}", file=sys.stderr)
        return 1
    print(f"{result.output.strip()} {result.session_id}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="run one tiny prompt and print ok <session id>")
    if parser.parse_args().smoke:
        sys.exit(smoke())
    print(runtime_from_env().readiness().model_dump_json())
