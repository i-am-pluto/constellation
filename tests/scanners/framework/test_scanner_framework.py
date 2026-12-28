from __future__ import annotations

import pytest

from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.incremental import IncrementalCache
from constellation.graph.scanners.store import MemoryScanStateStore
from constellation.graph.scanners.registry import ScannerRegistry, discover
from constellation.graph.scanners.walker import build_repo_context, classify, walk_repo


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "app.py").write_text("print('a')\n")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.go").write_text("package b\n")
    return tmp_path


def ctx(root):
    return build_repo_context(root, name="Demo")


def test_incremental_first_second_edit_delete(repo):
    cache = IncrementalCache(MemoryScanStateStore())
    c = ctx(repo)
    cs = cache.changed_files(c)
    assert cs.first_scan and cs.touched == ["Dockerfile", "app.py", "sub/b.go"]
    cache.commit(cs.scan_id)

    cs = cache.changed_files(c)
    assert cs.empty and not cs.first_scan
    cache.commit(cs.scan_id)

    (repo / "app.py").write_text("print('b')\n")
    cs = cache.changed_files(c)
    assert cs.changed == ["app.py"] and cs.added == [] and cs.deleted == []
    cache.commit(cs.scan_id)

    (repo / "sub" / "b.go").unlink()
    (repo / "new.py").write_text("x=1\n")
    cs = cache.changed_files(c)
    assert cs.deleted == ["sub/b.go"] and cs.added == ["new.py"] and cs.touched == ["new.py"]


def test_uncommitted_scan_does_not_persist(repo):
    cache = IncrementalCache(MemoryScanStateStore())
    c = ctx(repo)
    cache.changed_files(c)
    assert cache.changed_files(c).first_scan
    with pytest.raises(KeyError):
        cache.commit("nope")


def test_repos_isolated(repo, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "x.py").write_text("1")
    cache = IncrementalCache(MemoryScanStateStore())
    cs = cache.changed_files(ctx(repo))
    cache.commit(cs.scan_id)
    assert cache.changed_files(build_repo_context(other, name="Other")).first_scan


def test_walker_gitignore_and_size(repo):
    (repo / ".gitignore").write_text("*.log\nbuild/\n!keep.log\n/secret.txt\nsub/*.tmp\n")
    (repo / "a.log").write_text("x")
    (repo / "keep.log").write_text("x")
    (repo / "build").mkdir()
    (repo / "build" / "o.py").write_text("x")
    (repo / "secret.txt").write_text("x")
    (repo / "sub" / "z.tmp").write_text("x")
    (repo / "sub" / "deep").mkdir()
    (repo / "sub" / "deep" / "secret.txt").write_text("x")
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text("x")
    (repo / "big.bin").write_bytes(b"0" * 200)
    paths = [e.path for e in walk_repo(repo, max_file_bytes=100)]
    assert "a.log" not in paths and "build/o.py" not in paths and "secret.txt" not in paths
    assert "sub/z.tmp" not in paths and "big.bin" not in paths and ".git/config" not in paths
    assert "keep.log" in paths and "sub/deep/secret.txt" in paths and "app.py" in paths


def test_classify():
    assert classify("Dockerfile") == "dockerfile"
    assert classify("svc/docker-compose.yml") == "compose"
    assert classify("k/kustomization.yaml") == "kustomize"
    assert classify(".github/workflows/ci.yml") == "ci"
    assert classify("main.tf") == "terraform"
    assert classify("a/b.py") == "python"
    assert classify("deploy.yaml") == "yaml"


def test_repo_context_defaults(repo):
    c = build_repo_context(repo, name="Payments-API", head_sha="abc")
    assert c.repo_id == "repository:payments-api" and c.head_sha == "abc"


class Fake(Scanner):
    name = "fake"

    def __init__(self, ok=True):
        self.ok = ok

    def supports(self, repo_ctx: RepoContext) -> bool:
        return self.ok

    def scan(self, repo_ctx, changed_files=None):
        return ScanResult()


def test_registry_select_and_duplicates(repo):
    reg = ScannerRegistry([Fake()])
    assert [s.name for s in reg.select(ctx(repo))] == ["fake"]
    assert ScannerRegistry([Fake(False)]).select(ctx(repo)) == []
    with pytest.raises(ValueError):
        reg.register(Fake())


def test_discover_package(tmp_path, monkeypatch):
    pkg = tmp_path / "fakescanners"
    (pkg / "one").mkdir(parents=True)
    (pkg / "empty").mkdir()
    (pkg / "__init__.py").write_text("")
    for d in ("one", "empty"):
        (pkg / d / "__init__.py").write_text("")
    (pkg / "one" / "scanner.py").write_text(
        "from constellation.graph.scanners.models import ScanResult\n"
        "from constellation.graph.scanners.ports import Scanner\n"
        "class One(Scanner):\n"
        "    name='one'\n"
        "    def supports(self, c): return True\n"
        "    def scan(self, c, changed_files=None): return ScanResult()\n"
        "SCANNER = One\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    import fakescanners
    reg = discover(fakescanners)
    assert [s.name for s in reg.list()] == ["one"]


def test_discover_real_package_ok():
    assert isinstance(discover().list(), list)
