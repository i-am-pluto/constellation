"""Guards that keep Constellation a standalone product.

The code was first written inside one company. These tests fail if company host names,
internal tools or personal paths creep back into the shipped files.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Words that only make sense inside the original company or on its author's laptop.
COMPANY_WORDS = re.compile(r"ia55|devex|dabasp|radar|kerberos|krb5|chotu|arcesium|datarails|nexus\.", re.IGNORECASE)
SHIPPED = ["constellation", "tests", "docs", "dev", "fixtures", "Dockerfile", "docker-compose.yml",
           ".env.example", "README.md", "DESIGN.md", "pyproject.toml"]
# Planning notes describe the clean-up itself, so they may name what was removed.
SKIPPED_DIRS = {ROOT / "docs" / "plans"}
TEXT_SUFFIXES = {".py", ".md", ".json", ".yml", ".yaml", ".toml", ".sql", ".html", ".js", ".css", ".sh", ".txt", ""}


def shipped_text_files() -> list[Path]:
    files: list[Path] = []
    for name in SHIPPED:
        path = ROOT / name
        candidates = [path] if path.is_file() else sorted(path.rglob("*")) if path.is_dir() else []
        for f in candidates:
            if not f.is_file() or f.suffix not in TEXT_SUFFIXES or "__pycache__" in f.parts:
                continue
            if any(f.is_relative_to(d) for d in SKIPPED_DIRS) or f == Path(__file__):
                continue
            files.append(f)
    return files


def test_no_company_references() -> None:
    hits = []
    for f in shipped_text_files():
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in COMPANY_WORDS.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            hits.append(f"{f.relative_to(ROOT)}:{line}: {m.group(0)}")
    assert hits == [], "company-specific references remain:\n" + "\n".join(hits[:50])
