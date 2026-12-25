"""Static checks on the container files; no docker daemon or network needed."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_dockerfile_contract():
    t = (ROOT / "Dockerfile").read_text()
    assert "FROM python:3.12-slim" in t
    assert "HEALTHCHECK" in t and "/api/health" in t
    assert 'CMD ["python", "-m", "constellation"]' in t
    assert "\nUSER constellation" in t


def test_compose_services():
    c = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert set(c["services"]) == {"app", "db"}
    assert c["services"]["db"]["image"] == "postgres:16"
    assert "DATABASE_URL" in c["services"]["app"]["environment"]


def test_dockerignore_excludes_noise():
    t = (ROOT / ".dockerignore").read_text()
    assert ".git" in t and "__pycache__" in t


def _image_env() -> dict[str, str]:
    import re
    block = (ROOT / "Dockerfile").read_text().split("ENV ", 1)[1].split("\n\n", 1)[0]
    return dict(re.findall(r"(\w+)=(\S+?)\s*\\?$", block, re.M))


def test_data_volume_holds_the_data_dir():
    """Vendor plugin copies live in the data dir: off the volume, a rebuilt container loses them."""
    app = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["app"]
    targets = [v.split(":")[1] for v in app["volumes"] if v.startswith("appdata:")]
    assert targets == [_image_env()["CONSTELLATION_DATA_DIR"]]


def test_harness_reaches_mcp_inside_the_container():
    env = _image_env()
    assert env["CONSTELLATION_INTERNAL_URL"] == f"http://127.0.0.1:{env['CONSTELLATION_PORT']}"
