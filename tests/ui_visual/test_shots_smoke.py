"""Smoke test for dev/ui/shots.py. Skips cleanly when Playwright is not installed (dev-only tooling)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("playwright")
pytestmark = pytest.mark.dev_ui

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("mode", ["empty", "seeded"])
def test_shots_write_manifest_and_real_pngs(mode, tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "dev/ui/shots.py"), "--mode", mode, "--out", str(tmp_path)],
                       cwd=ROOT, capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    pages = json.loads((ROOT / "dev/ui/pages.json").read_text())
    assert [p["name"] for p in manifest["pages"]] == [p["name"] for p in pages]
    for p in manifest["pages"]:
        assert p["status"] in ("ok", "missing"), p
        png = tmp_path / f"{p['name']}__{mode}.png"
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and png.stat().st_size > 1000, png
    if mode == "seeded":
        s = manifest["seed"]["summary"]
        assert s["applications"] >= 1 and s["deployments"] >= 2 and s["low_confidence_facts"] >= 1
        assert s["open_gap_questions"] >= 1 and s["tasks"] == 2 and s["sessions"] == 2
