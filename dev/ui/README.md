Needs the test Postgres on 127.0.0.1:55442 (`docker start constellation-testdb`; `dev/run-tests.sh` starts one).
Install from the repo root into a separate venv: `python -m venv /tmp/uidev && /tmp/uidev/bin/pip install -r dev/ui/requirements-dev.txt`.
Then `/tmp/uidev/bin/playwright install chromium` (if corporate TLS blocks the download, ask IT for the CA bundle; do not disable verification).
Run: `python dev/ui/shots.py --mode empty|seeded --out /tmp/ui-shots/<run>/` (uses the venv's python; throwaway DB `constellation_shots_<mode>` is dropped at the end).
Output: `<page>__<mode>.png` per page in `pages.json` and `manifest.json` (status code, title, console errors, failed requests; 404 = `missing`).
Exit code is 1 if any page returned 5xx. Smoke test: `pytest tests/ui_visual -q -rs`.
