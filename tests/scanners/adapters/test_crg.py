"""Tests: hand-written fixture (legacy schema) plus a scrubbed real-run fixture (code-review-graph 2.4.0.1)."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

from constellation.graph.models import SOURCE_RE
from constellation.scanners.adapters.crg import CrgScanner
from constellation.scanners.adapters.scanner import scanners
from constellation.scanners.base import RepoContext
from constellation.scanners.registry import discover

SCHEMA = """
CREATE TABLE metadata(key TEXT, value TEXT);
CREATE TABLE nodes(kind TEXT, name TEXT, qualified_name TEXT, file_path TEXT, line_start INT, line_end INT,
  language TEXT, is_test INT, file_hash TEXT);
CREATE TABLE edges(kind TEXT, source_qualified TEXT, target_qualified TEXT, file_path TEXT, line INT,
  confidence REAL, confidence_tier TEXT);
"""


def make_db(path: Path, root: Path, version="fixture-v1"):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    c.execute("INSERT INTO metadata VALUES('schema_version', ?)", (version,))
    r = f"{root.resolve()}/"
    c.executemany("INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?)", [
        ("File", "a.py", f"{r}a.py", f"{r}a.py", 1, 20, "python", 0, "h1"),
        ("File", "b.py", f"{r}b.py", f"{r}b.py", 1, 5, "python", 0, "h2"),
        ("Function", "foo", f"{r}a.py::foo", f"{r}a.py", 3, 9, "python", 0, None),
        ("Function", "bar", f"{r}b.py::bar", f"{r}b.py", 1, 4, "python", 0, None),
        ("Test", "test_bar", f"{r}b.py::test_bar", f"{r}b.py", 5, 5, "python", 1, None),
    ])
    c.executemany("INSERT INTO edges VALUES(?,?,?,?,?,?,?)", [
        ("CALLS", f"{r}a.py::foo", f"{r}b.py::bar", f"{r}a.py", 5, 1.0, "EXTRACTED"),
        ("CALLS", f"{r}a.py::foo", "print", f"{r}a.py", 6, 1.0, "EXTRACTED"),
        ("CALLS", f"{r}b.py::bar", f"{r}a.py::foo", f"{r}b.py", 2, 0.7, "INFERRED"),
        ("REFERENCES", f"{r}a.py::foo", f"{r}b.py::bar", f"{r}a.py", 7, 1.0, "EXTRACTED"),
    ])
    c.commit()
    c.close()


def ctx(root: Path) -> RepoContext:
    return RepoContext(root=root, repo_id="repository:demo", name="demo")


def runner_for(root: Path, calls: list, version="fixture-v1", rc=0):
    def run(args, cwd=None, timeout=0, env=None):
        calls.append(list(args))
        if "build" in args and rc == 0:
            make_db(Path(args[args.index("--data-dir") + 1]) / "graph.db", root, version)
        return subprocess.CompletedProcess(args, rc, "", "")
    return run


def scanner(root, calls=None, **kw):
    return CrgScanner(runner=runner_for(root, [] if calls is None else calls, **kw),
                      which=lambda _: "/usr/bin/code-review-graph")


def test_full_scan_maps_facts(tmp_path):
    calls = []
    res = scanner(tmp_path, calls).scan(ctx(tmp_path))
    assert not res.nodes and not res.edges
    by = {(f.kind, f.key): f for f in res.code_facts}
    assert ("file", "a.py") in by and ("symbol", "a.py::foo") in by
    assert by[("symbol", "b.py::test_bar")].props["is_test"] is True
    assert by[("call", "a.py::foo>b.py::bar")].confidence == 0.9
    assert by[("call", "a.py::foo>print")].confidence == 0.4  # unresolved
    assert by[("call", "b.py::bar>a.py::foo")].confidence <= 0.7
    assert not any(f.kind == "REFERENCES" for f in res.code_facts)
    for f in res.code_facts:
        assert f.source == "scanner:crg+tool:code-review-graph" and SOURCE_RE.match(f.source)
        assert f.repo_id == "repository:demo" and str(tmp_path) not in (f.path or "") + f.key
    flat = [a for c in calls for a in c]
    assert not {"install", "init", "uninstall"} & set(flat)


def test_changed_files_filter(tmp_path):
    res = scanner(tmp_path).scan(ctx(tmp_path), ["b.py"])
    assert {f.path for f in res.code_facts} == {"b.py"}


def test_unknown_schema_version_degrades(tmp_path):
    s = scanner(tmp_path, version="99")
    assert s.scan(ctx(tmp_path)).code_facts == [] and "schema version" in s.warnings[0]


def test_build_failure_degrades(tmp_path):
    s = scanner(tmp_path, rc=2)
    assert s.scan(ctx(tmp_path)).code_facts == [] and s.warnings


def test_supports_false_when_absent(tmp_path):
    assert CrgScanner(which=lambda _: None).supports(ctx(tmp_path)) is False


def test_supports_false_when_version_fails_or_raises(tmp_path):
    bad = lambda a, **k: subprocess.CompletedProcess(a, 1, "", "")  # noqa: E731
    assert CrgScanner(runner=bad, which=lambda _: "/x").supports(ctx(tmp_path)) is False

    def boom(a, **k):
        raise OSError("nope")
    assert CrgScanner(runner=boom, which=lambda _: "/x").supports(ctx(tmp_path)) is False


def test_supports_true_when_present(tmp_path):
    ok = lambda a, **k: subprocess.CompletedProcess(a, 0, "1.0", "")  # noqa: E731
    assert CrgScanner(runner=ok, which=lambda _: "/x").supports(ctx(tmp_path)) is True


def test_discovery(tmp_path):
    assert [s.name for s in scanners()] == ["crg"]
    assert "crg" in [s.name for s in discover().list()]


# ---- real tool output (code-review-graph 2.4.0.1 run on fixtures/sample-app, scrubbed) ----
import json  # noqa: E402
from collections import Counter  # noqa: E402

REAL = Path(__file__).parent / "fixtures" / "real" / "crg-2.4.0.1-sample-app.json"


def make_real_db(path: Path, root: Path):
    data = json.loads(REAL.read_text().replace(data_root(), str(root.resolve())))
    c = sqlite3.connect(path)
    c.executescript(SCHEMA.replace("confidence_tier TEXT", "confidence_tier TEXT, target_resolution TEXT"))
    c.executemany("INSERT INTO metadata VALUES(?,?)", [(m["key"], m["value"]) for m in data["metadata"]])
    for n in data["nodes"]:
        c.execute("INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?)", tuple(n[k] for k in (
            "kind", "name", "qualified_name", "file_path", "line_start", "line_end", "language", "is_test", "file_hash")))
    for e in data["edges"]:
        c.execute("INSERT INTO edges VALUES(?,?,?,?,?,?,?,?)", tuple(e[k] for k in (
            "kind", "source_qualified", "target_qualified", "file_path", "line", "confidence", "confidence_tier",
            "target_resolution")))
    c.commit()
    c.close()


def data_root() -> str:
    return json.loads(REAL.read_text())["repo_root"]


def real_scanner(root, calls=None):
    def run(args, cwd=None, timeout=0, env=None):
        if calls is not None:
            calls.append(list(args))
        if "build" in args:
            make_real_db(Path(args[args.index("--data-dir") + 1]) / "graph.db", root)
        return subprocess.CompletedProcess(args, 0, "", "")
    return CrgScanner(runner=run, which=lambda _: "/x")


def test_real_output_maps(tmp_path):
    s = real_scanner(tmp_path)
    res = s.scan(ctx(tmp_path))
    assert s.warnings == []
    assert Counter(f.kind for f in res.code_facts) == {"file": 5, "symbol": 4, "call": 5, "import": 2}
    by = {(f.kind, f.key): f for f in res.code_facts}
    assert ("symbol", "backend/app.py::Checkout.pay") in by and ("symbol", "frontend/src/index.ts::loadOrders") in by
    ok = by[("call", "backend/app.py::Checkout.pay>backend/app.py::notify")]
    assert ok.confidence == 0.9 and ok.props["resolution"] == "extracted"
    assert by[("call", "backend/app.py::notify>post")].confidence == 0.2  # tool's own UNRESOLVED confidence
    assert by[("import", "backend/app.py>flask")].confidence == 0.4
    assert all(f.source == "scanner:crg+tool:code-review-graph" and str(tmp_path) not in f.key for f in res.code_facts)
    assert not any(f.kind in {"yamlpath", "jsonpath", "contains"} for f in res.code_facts)


def test_real_output_deterministic_and_changed_filter(tmp_path):
    a = real_scanner(tmp_path).scan(ctx(tmp_path))
    b = real_scanner(tmp_path).scan(ctx(tmp_path))
    assert [(f.kind, f.key) for f in a.code_facts] == [(f.kind, f.key) for f in b.code_facts]
    only = real_scanner(tmp_path).scan(ctx(tmp_path), ["frontend/src/index.ts"])
    assert {f.path for f in only.code_facts} == {"frontend/src/index.ts"}


def test_repo_pollution_removed(tmp_path):
    def run(args, cwd=None, timeout=0, env=None):
        if "build" in args:
            (tmp_path / ".code-review-graph").mkdir()
            make_real_db(Path(args[args.index("--data-dir") + 1]) / "graph.db", tmp_path)
        return subprocess.CompletedProcess(args, 0, "", "")
    CrgScanner(runner=run, which=lambda _: "/x").scan(ctx(tmp_path))
    assert not (tmp_path / ".code-review-graph").exists()
    (tmp_path / ".code-review-graph").mkdir()  # pre-existing dir is left alone
    CrgScanner(runner=run, which=lambda _: "/x").scan(ctx(tmp_path))
    assert (tmp_path / ".code-review-graph").exists()
