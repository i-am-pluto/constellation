"""Cancelling a run (the chat's Stop button) must not leave the CLI running and spending."""

import asyncio
import os
import sys

from constellation.harness.runtime.models import RunRequest
from constellation.harness.runtime.claude_code import ClaudeCodeRuntime


def test_cancel_kills_the_cli(tmp_path):
    pid_file = tmp_path / "pid"
    binary = tmp_path / "claude"
    binary.write_text(f"""#!{sys.executable}
import os, sys, time
if "auth" in sys.argv:
    print('{{"loggedIn": true}}'); sys.exit(0)
open({str(pid_file)!r}, "w").write(str(os.getpid()))
time.sleep(60)
""")
    binary.chmod(0o755)

    async def go():
        task = asyncio.create_task(ClaudeCodeRuntime(binary=str(binary)).run(
            RunRequest(system_prompt="s", prompt="p")))
        for _ in range(200):
            if pid_file.exists() and pid_file.read_text():
                break
            await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return int(pid_file.read_text())

    pid = asyncio.run(go())
    try:
        os.kill(pid, 0)
        raise AssertionError("the CLI is still running")
    except ProcessLookupError:
        pass
