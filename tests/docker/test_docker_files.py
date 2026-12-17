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
