"""Docker container logs, read-only. Uses the `docker` CLI of the user the service runs as, so it works on a host.

Which containers belong to an application comes from the edge's connection info; this tool can read any of them.
"""

from __future__ import annotations

import re
import subprocess
from typing import Any

from constellation.integrations.vendors.local_server.exceptions import DockerError

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # never starts with "-", so it cannot become a flag
SINCE = re.compile(r"(\d+[smh])+|\d{4}-\d{2}-\d{2}(T[0-9:.]+(Z|[+-]\d{2}:\d{2})?)?")
MAX_LINES = 2000
MAX_CHARS = 40_000
SCAN_LINES = 20_000  # how far back a `contains` search looks


def run_command(argv: list[str]) -> tuple[int, str]:
    # stderr joins stdout: containers log to both, and the order between them matters
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                          timeout=60)
    return done.returncode, done.stdout


def _docker(*args: str) -> list[str]:
    code, out = run_command(["docker", *args])
    if code != 0:
        raise DockerError(out.strip()[-500:] or f"docker exited with {code}")
    return out.splitlines()


def check() -> dict[str, Any]:
    try:
        return {"ok": True, "detail": f"{len(list_containers())} containers"}
    except Exception as exc:  # a check reports, it never raises
        return {"ok": False, "detail": str(exc)[:300]}


def list_containers() -> list[dict[str, str]]:
    """Every container on this machine, running or not: name, image and status."""
    rows = _docker("ps", "--all", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}")
    return [dict(zip(("name", "image", "status"), row.split("\t"))) for row in rows]


def container_logs(container: str, since: str = "24h", contains: str | None = None, tail: int = 500) -> dict[str, Any]:
    """Timestamped log lines of one container since `since` (like 1h, 24h or 2026-01-31T08:00:00Z), newest last.
    `contains` keeps only lines with that text, ignoring case. `truncated` true means older lines were left out."""
    if not NAME.fullmatch(container):
        raise ValueError("container must be a container name or id")
    if not SINCE.fullmatch(since):
        raise ValueError("since must look like 30m, 24h or 2026-01-31T08:00:00Z")
    tail = max(1, min(int(tail), MAX_LINES))
    scanned = SCAN_LINES if contains else tail + 1  # one extra line tells us whether older ones exist
    lines = _docker("logs", "--timestamps", "--since", since, "--tail", str(scanned), container)
    read, truncated = len(lines), bool(contains) and len(lines) >= SCAN_LINES
    if contains:
        lines = [line for line in lines if contains.lower() in line.lower()]
    if len(lines) > tail:
        lines, truncated = lines[-tail:], True
    kept, size = [], 0
    for line in reversed(lines):
        line = line[:2000]
        size += len(line) + 1
        if size > MAX_CHARS:
            truncated = True
            break
        kept.append(line)
    return {"container": container, "since": since, "read": read, "lines": kept[::-1], "truncated": truncated}
