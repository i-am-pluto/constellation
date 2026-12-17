"""Print markdown files under ROOT, oldest first, with last change time (git commit or mtime)."""
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
rows = []
for f in root.rglob("*.md"):
    if ".git" in f.parts:
        continue
    rel = f.relative_to(root).as_posix()
    out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI", "--", rel],
                         capture_output=True, text=True).stdout.strip()
    ts = out or datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()
    rows.append((ts, rel))
for ts, rel in sorted(rows):
    print(ts, rel)
