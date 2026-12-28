import shutil
from pathlib import Path

import pytest

from constellation.graph.model.models import EdgeType, source_rank
from constellation.graph.scanners.models import RepoContext
from constellation.graph.scanners.registry import discover
from constellation.graph.scanners.treesitter.extract import extract_file
from constellation.graph.scanners.treesitter.scanner import TreeSitterScanner

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture()
def repo(tmp_path):
    dst = tmp_path / "mono"
    shutil.copytree(FIX, dst)
    return RepoContext(root=dst, repo_id="repository:mono", name="mono")


def facts(res, kind):
    return [f for f in res.code_facts if f.kind == kind]


def test_registry_discovers_scanner():
    assert "treesitter" in [s.name for s in discover().list()]


def test_supports(repo, tmp_path):
    s = TreeSitterScanner()
    assert s.supports(repo)
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty" / "a.txt").write_text("x")
    assert not s.supports(RepoContext(root=tmp_path / "empty", repo_id="repository:e", name="e"))


def test_python_and_ts_facts(repo):
    res = TreeSitterScanner().scan(repo)
    syms = {f.key for f in facts(res, "symbol")}
    assert "backend/app/main.py::list_orders" in syms
    assert "backend/app/main.py::Service.run" in syms
    assert "frontend/src/api.ts::loadOrders" in syms
    assert "frontend/src/api.ts::pay" in syms
    assert "frontend/src/api.ts::Client.list" in syms
    routes = {(f.props["method"], f.props["route"]) for f in facts(res, "route")}
    assert routes == {("GET", "/api/orders"), ("POST", "/api/orders/{order_id}/pay")}
    calls = {(f.props["caller"], f.props["callee"]) for f in facts(res, "call")}
    assert ("list_orders", "helper") in calls and ("Service.run", "helper") in calls
    imports = {f.props["module"] for f in facts(res, "import")}
    assert {"requests", "shared_lib", "./util", "axios"} <= imports
    urls = {f.props["url"] for f in facts(res, "http_call")}
    assert "{}/api/orders" in urls and "/api/orders/{}/pay" in urls
    sym = next(f for f in facts(res, "symbol") if f.key.endswith("::list_orders"))
    assert sym.props["line"] == 14 and sym.path == "backend/app/main.py"


def test_metadata(repo):
    res = TreeSitterScanner().scan(repo)
    for x in [*res.code_facts, *res.edges, *res.nodes]:
        assert x.source == "scanner:treesitter" and source_rank(x.source) == 2
        assert 0.8 <= x.confidence <= 0.95
    assert all(f.repo_id == "repository:mono" for f in res.code_facts)


def test_lifted_edges_only_cross_service(repo):
    res = TreeSitterScanner().scan(repo)
    dep = {(e.src, e.dst): e for e in res.edges if e.type == EdgeType.DEPENDS_ON}
    assert ("application:frontend", "application:backend") in dep
    assert ("application:backend", "application:shared_lib") in dep  # internal package import
    assert dep[("application:frontend", "application:backend")].confidence == 0.9
    called = {(e.src, e.dst) for e in res.edges if e.type == EdgeType.CALLED_BY}
    assert called == {("application:backend", "application:frontend")}
    # external URL (third-party / example.com) never lifted; no edge to itself
    assert len(dep) == 2
    assert {n.id for n in res.nodes} == {"application:frontend", "application:backend", "application:shared_lib"}


def test_incremental_changed_files(repo):
    s = TreeSitterScanner()
    s.scan(repo)
    res = s.scan(repo, ["frontend/src/util.ts"])
    assert {f.path for f in res.code_facts} == {"frontend/src/util.ts"}
    # edges still lifted from cached facts of unchanged files
    assert any(e.type == EdgeType.DEPENDS_ON for e in res.edges)
    # edit a file: new content is re-parsed
    util = repo.root / "frontend/src/util.ts"
    util.write_text("export function other() { return 2; }\n")
    res = s.scan(repo, ["frontend/src/util.ts"])
    assert [f.key for f in facts(res, "symbol")] == ["frontend/src/util.ts::other"]
    # removing the route removes the edge
    (repo.root / "backend/app/main.py").write_text("x = 1\n")
    res = s.scan(repo, ["backend/app/main.py"])
    assert not [e for e in res.edges if e.dst == "application:backend"]


def test_idempotent(repo):
    a = TreeSitterScanner().scan(repo)
    b = TreeSitterScanner().scan(repo)
    assert [f.key for f in a.code_facts] == [f.key for f in b.code_facts]
    assert [e.id for e in a.edges] == [e.id for e in b.edges]


def test_unsupported_grammar_skipped_with_note(repo, monkeypatch):
    import constellation.graph.scanners.treesitter.scanner as sc
    monkeypatch.setattr(sc, "language_available", lambda lang: lang != "tsx")
    s = TreeSitterScanner()
    res = s.scan(repo)
    assert any("tsx" in n for n in s.notes)
    assert not [f for f in res.code_facts if f.path.endswith(".tsx")]


def test_unknown_files_ignored(repo):
    (repo.root / "backend" / "notes.rb").write_text("puts 1\n")
    (repo.root / "backend" / "broken.py").write_text("def (:\n")
    res = TreeSitterScanner().scan(repo)  # syntax errors tolerated
    assert not [f for f in res.code_facts if f.path.endswith(".rb")]


def test_java_routes():
    src = b'''import org.x.Y;
@RestController
@RequestMapping("/api")
class C {
  @GetMapping("/users/{id}")
  public String get() { return svc.find(); }
  @RequestMapping(value="/z", method=RequestMethod.POST)
  public void z() {}
}'''
    ff = extract_file("java", src)
    assert {(r["method"], r["route"]) for r in ff.routes} == {("GET", "/api/users/{id}"), ("POST", "/api/z")}
    assert ff.imports[0]["module"] == "org.x.Y"
    assert any(c["callee"] == "svc.find" for c in ff.calls)


def test_go_routes_and_http():
    src = b'''package main
import ("net/http"; "fmt")
func main() {
  http.HandleFunc("/health", h)
  r.GET("/api/items", list)
  http.Get("http://items/api/items")
}
func (s *Srv) Run() { fmt.Println("x") }'''
    ff = extract_file("go", src)
    assert {r["route"] for r in ff.routes} == {"/health", "/api/items"}
    assert ff.http_calls[0]["url"] == "http://items/api/items"
    assert {s["qualname"] for s in ff.symbols} == {"main", "Srv.Run"}
    assert {i["module"] for i in ff.imports} == {"net/http", "fmt"}
