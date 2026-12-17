"""Static checks on what the image must contain and must not contain (T114)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_image_has_kerberos_client_and_no_dev_tooling():
    t = (ROOT / "Dockerfile").read_text()
    assert "krb5-user" in t and "curl" in t and "/etc/krb5.conf" in t
    assert "playwright" not in t.lower() and "chromium" not in t.lower()
    assert "playwright" not in (ROOT / "pyproject.toml").read_text().lower()


def test_compose_runs_as_configurable_uid_and_mounts_credentials_read_only():
    t = (ROOT / "docker-compose.yml").read_text()
    assert 'user: "${CONSTELLATION_UID:-10001}:${CONSTELLATION_GID:-10001}"' in t
    assert "/run/claude/.credentials.json:ro" in t


def test_httpx_is_a_runtime_dependency_so_the_superset_plugin_loads_in_the_image():
    import tomllib
    proj = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert any(d.startswith("httpx") for d in proj["dependencies"])
    assert "[dev]" not in (ROOT / "Dockerfile").read_text()  # the image installs runtime deps only
