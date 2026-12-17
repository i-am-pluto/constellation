"""Open every page in Chromium and save full-page screenshots plus a manifest. Dev only.

    python dev/ui/shots.py --mode empty|seeded --out docs/ui-review/<run>/

Creates a throwaway database constellation_shots_<mode>_<pid> on the test Postgres, runs the app with uvicorn on a free
port, and drops the database at the end. Exits 1 if any page returned 5xx.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ADMIN_URL = os.environ.get("SHOTS_PG_ADMIN_URL", "postgresql://postgres:constellation_test@127.0.0.1:55442/postgres")
VIEWPORT = {"width": 1366, "height": 768}


def db_url(admin_url: str, name: str) -> str:
    return admin_url.rsplit("/", 1)[0] + "/" + name


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def drop_db(name: str) -> None:
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def start_app(url: str, port: int, log) -> subprocess.Popen:
    env = {**os.environ, "DATABASE_URL": url}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "constellation.api.app:create_app", "--factory",
                             "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(100):
        if proc.poll() is not None:
            break
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).close()
            return proc
        except OSError:
            time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("app did not become healthy")


def shoot(base: str, pages: list[dict], ids: dict, mode: str, out: Path) -> list[dict]:
    from playwright.sync_api import sync_playwright

    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport=VIEWPORT)
        for spec in pages:
            path = spec["path"].format(**ids)
            page = ctx.new_page()
            console, failed = [], []
            page.on("console", lambda m, c=console: c.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e, c=console: c.append(f"pageerror: {e}"))
            page.on("requestfailed", lambda r, f=failed: f.append(f"{r.url} {r.failure}"))
            page.on("response", lambda r, f=failed: f.append(f"{r.status} {r.url}") if r.status >= 400 else None)
            entry = {"name": spec["name"], "path": path, "status_code": None, "title": None, "status": "ok",
                     "console_errors": console, "failed_requests": failed,
                     "screenshot": f"{spec['name']}__{mode}.png"}
            try:
                resp = page.goto(base + path, wait_until="load", timeout=15000)
                page.wait_for_timeout(500)
                entry["status_code"] = resp.status if resp else None
                entry["title"] = page.title()
                page.screenshot(path=str(out / entry["screenshot"]), full_page=True)
                if entry["status_code"] == 404:
                    entry["status"] = "missing"
                elif entry["status_code"] and entry["status_code"] >= 500:
                    entry["status"] = "error"
            except Exception as exc:  # navigation failure is recorded, never a crash
                entry["status"], entry["error"] = "error", f"{type(exc).__name__}: {exc}"[:300]
            page.close()
            results.append(entry)
        browser.close()
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["empty", "seeded"], required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f"constellation_shots_{args.mode}_{os.getpid()}"  # unique so parallel runs do not collide
    url = db_url(ADMIN_URL, name)
    pages = json.loads((HERE / "pages.json").read_text())
    drop_db(name)
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    proc = None
    log = tempfile.NamedTemporaryFile("w+", suffix=".log", prefix="shots-app-")
    try:
        ids = {"app_id": "application:sample-app", "finished_job": "sess-finished-0001",
               "waiting_job": "sess-waiting-0002"}
        seed_info = None
        if args.mode == "seeded":
            sys.path.insert(0, str(HERE))
            from seed import seed

            seed_info = seed(url)
            ids.update({k: seed_info[k] for k in ("app_id", "finished_job", "waiting_job")})
        port = free_port()
        proc = start_app(url, port, log)
        results = shoot(f"http://127.0.0.1:{port}", pages, ids, args.mode, out)
    except Exception:
        log.seek(0)
        print(log.read()[-2000:], file=sys.stderr)
        raise
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        drop_db(name)
        log.close()
    manifest = {"mode": args.mode, "viewport": VIEWPORT, "seed": seed_info, "pages": results}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    for r in results:
        print(f"{r['status']:8} {r['status_code']!s:5} {r['path']:50} {r['title']!r}")
    return 1 if any((r["status_code"] or 0) >= 500 for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
