"""Static checks on the container files: what the image must and must not contain."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_image_has_no_dev_tooling():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "playwright" not in dockerfile.lower() and "chromium" not in dockerfile.lower()
    assert "playwright" not in (ROOT / "pyproject.toml").read_text().lower()
    assert "[dev]" not in dockerfile  # the image installs runtime dependencies only


def test_compose_publishes_on_loopback_and_mounts_repos_read_only():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert '"127.0.0.1:' in compose and "0.0.0.0:" not in compose
    assert ":/repos:ro" in compose
    assert ".credentials.json" not in compose  # no borrowed Claude Code login


def test_runtime_dependencies_cover_vendors():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    for name in ("httpx", "mcp", "cryptography"):
        assert any(d.startswith(name) for d in deps), name
