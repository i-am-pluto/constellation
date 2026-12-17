from __future__ import annotations

from pathlib import Path

import pytest

from constellation.scanners.base import ScanResult
from constellation.scanners.configs.scanner import scanners
from constellation.scanners.registry import discover
from constellation.scanners.walker import build_repo_context

FILES = {
    "svc/Dockerfile": (
        "# comment\nFROM python:3.12-slim AS build\nEXPOSE 1111\n"
        "FROM python:3.12-slim\nWORKDIR /app\nEXPOSE 8080/tcp 9090\n"
        'ENTRYPOINT ["python", "-m", "demo"]\nCMD ["--serve"]\n'
    ),
    "docker-compose.yml": (
        "services:\n  api:\n    build: ./svc\n    ports: ['8080:80']\n    depends_on: [db, cache]\n"
        "  worker:\n    build: .\n    depends_on:\n      db: {condition: service_healthy}\n      ghost: {}\n"
        "  db:\n    image: postgres:15\n  cache:\n    image: redis:7\n    expose: ['6379']\n"
    ),
    ".gitlab-ci.yml": (
        "stages: [test, deploy]\nvariables: {A: b}\n.hidden:\n  script: [echo]\n"
        "unit:\n  stage: test\n  script:\n    - pip install .\n    - pytest -q\n"
        "ship:\n  stage: deploy\n  script: [./deploy.sh]\n  environment:\n    name: staging\n"
    ),
    ".github/workflows/ci.yml": (
        "on: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - uses: actions/checkout@v4\n      - run: |\n          npm ci\n          npm test\n"
        "  release:\n    runs-on: ubuntu-latest\n    environment: production\n    steps:\n      - run: ./release.sh\n"
    ),
    "infra/main.tf": (
        'resource "aws_eks_cluster" "main" {\n  name = "demo-cluster"\n  tags = { x = "}" }\n}\n'
        'resource "aws_sqs_queue" "jobs" { name = "jobs" }\n'
        'resource "aws_s3_bucket" "data" {\n  bucket = "demo-data"\n}\n'
        'resource "aws_opensearch_domain" "logs" {\n  domain_name = "x"\n}\n'
        'module "net" {\n  source = "./modules/net"\n}\n# resource "aws_sqs_queue" "commented" {\n'
    ),
    "pyproject.toml": (
        '[project]\nname = "demo_app"\ndependencies = ["demo-lib>=1", "opensearch-py==2.0", "slack_sdk"]\n'
    ),
    "lib/pyproject.toml": '[project]\nname = "demo-lib"\ndependencies = ["requests"]\n',
    "web/package.json": '{"name": "@demo/web", "dependencies": {"@slack/web-api": "^6", "react": "18"}}',
    "java/pom.xml": (
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>org.demo</groupId>'
        "<artifactId>core</artifactId><dependencies><dependency><groupId>org.demo</groupId>"
        "<artifactId>util</artifactId></dependency></dependencies></project>"
    ),
    "java/util/pom.xml": (
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>org.demo</groupId>'
        "<artifactId>util</artifactId></project>"
    ),
    "go/go.mod": "module example.test/demo/tool\n\ngo 1.22\n\nrequire (\n\tgithub.com/x/y v1.0.0 // indirect\n)\n",
    "bad/package.json": "{not json",
    "bad/docker-compose.yml": "services: [unclosed",
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for rel, text in FILES.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "requirements.txt").write_text("# c\nflask==3\nopensearch-py\n-r other.txt\n")
    return tmp_path


@pytest.fixture
def ctx(repo):
    return build_repo_context(repo, name="Demo")


def by_name(name):
    return next(s for s in scanners() if s.name == name)


def ids(res: ScanResult, kind: str):
    return {n.id for n in res.nodes if n.type.value == kind}


def edge_set(res, t):
    return {(e.src, e.dst) for e in res.edges if e.type.value == t}


def test_discovery_and_supports(ctx):
    reg = discover()
    names = {s.name for s in reg.list()}
    assert {"config-dockerfile", "config-compose", "config-gitlab-ci", "config-github-actions",
            "config-terraform", "config-deps"} <= names
    assert all(s.supports(ctx) for s in scanners())


def test_nothing_supported_in_empty_repo(tmp_path):
    c = build_repo_context(tmp_path, name="Empty")
    assert not any(s.supports(c) for s in scanners())


def test_dockerfile(ctx):
    res = by_name("config-dockerfile").scan(ctx, ["svc/Dockerfile"])
    dep = next(n for n in res.nodes if n.type.value == "deployment")
    assert dep.props["base_image"] == "python:3.12-slim"
    assert dep.props["exposed_ports"] == ["8080", "9090"]
    assert dep.props["entrypoint"] == "python -m demo" and dep.props["cmd"] == "--serve"
    assert dep.confidence == 0.9 and dep.source == "scanner:config-dockerfile"
    app = next(n for n in res.nodes if n.type.value == "application")
    assert app.id == "application:svc" and app.confidence == 0.7
    assert ("application:svc", dep.id) in edge_set(res, "deployed_as")
    assert ("repository:demo", "application:svc") in edge_set(res, "contains")


def test_compose(ctx):
    res = by_name("config-compose").scan(ctx)
    assert ids(res, "deployment") == {f"deployment:demo:compose:{s}" for s in ("api", "worker", "db", "cache")}
    dep = lambda s: f"deployment:demo:compose:{s}"  # noqa: E731
    assert edge_set(res, "depends_on") == {
        (dep("api"), dep("db")), (dep("api"), dep("cache")), (dep("worker"), dep("db"))}  # ghost ignored
    assert ids(res, "application") == {"application:api", "application:worker"}
    api = next(n for n in res.nodes if n.id == dep("api"))
    assert api.props["exposed_ports"] == ["80"]


def test_gitlab_ci(ctx):
    res = by_name("config-gitlab-ci").scan(ctx)
    jobs = {f.key: f for f in res.code_facts if f.kind == "ci_job"}
    assert set(jobs) == {"gitlab:unit", "gitlab:ship"}
    assert jobs["gitlab:ship"].props["deploy"] and jobs["gitlab:ship"].props["environment"] == "staging"
    tests = [f for f in res.code_facts if f.kind == "ci_test_command"]
    assert [t.props["command"] for t in tests] == ["pytest -q"]
    assert "deployment:demo:env:staging" in ids(res, "deployment")
    assert all(f.repo_id == "repository:demo" and f.source == "scanner:config-gitlab-ci" for f in res.code_facts)


def test_github_actions(ctx):
    res = by_name("config-github-actions").scan(ctx)
    jobs = {f.key: f for f in res.code_facts if f.kind == "ci_job"}
    assert set(jobs) == {"github:test", "github:release"}
    assert jobs["github:test"].props["test_commands"] == ["npm test"]
    assert ids(res, "deployment") == {"deployment:demo:env:production"}


def test_terraform(ctx):
    res = by_name("config-terraform").scan(ctx)
    dep = next(n for n in res.nodes if n.type.value == "deployment")
    assert dep.id == "deployment:demo:tf:infra"
    assert dep.props["clusters"] == ["main"] and dep.props["queues"] == ["jobs"] and dep.props["buckets"] == ["data"]
    assert dep.props["modules"] == ["./modules/net"] and dep.props["resource_count"] == 4  # commented one ignored
    assert edge_set(res, "hosted_in") == {(dep.id, "connector:eks")}
    assert edge_set(res, "logs_in") == {(dep.id, "connector:opensearch")}
    assert all(e.confidence == 0.6 for e in res.edges)
    assert {f.kind for f in res.code_facts} == {"terraform_resource", "terraform_module"}


def test_deps_internal_and_connector_hints(ctx):
    res = by_name("config-deps").scan(ctx)
    apps = ids(res, "application")
    assert {"application:demo_app", "application:demo-lib", "application:demo-web", "application:core",
            "application:util", "application:tool"} <= apps
    dp = edge_set(res, "depends_on")
    assert ("application:demo_app", "application:demo-lib") in dp
    assert ("application:core", "application:util") in dp
    assert not any(src == "application:tool" for src, _ in dp)
    hints = {(e.src, e.dst, e.type.value, e.confidence) for e in res.edges if e.dst.startswith("connector:")}
    assert ("application:demo_app", "connector:opensearch", "logs_in", 0.6) in hints
    assert ("application:demo_app", "connector:slack", "notifies_via", 0.6) in hints
    assert ("application:demo-web", "connector:slack", "notifies_via", 0.6) in hints
    conn = next(n for n in res.nodes if n.id == "connector:opensearch")
    assert conn.props == {"category": "logs_search", "subtype": "opensearch"}
    root_req = next(n for n in res.nodes if n.props.get("path") == "requirements.txt")
    assert root_req.confidence == 0.7


def test_incremental_only_changed_files(ctx):
    res = by_name("config-deps").scan(ctx, ["lib/pyproject.toml"])
    assert ids(res, "application") == {"application:demo-lib"}
    assert by_name("config-compose").scan(ctx, ["svc/Dockerfile"]).nodes == []
    assert by_name("config-compose").scan(ctx, []).nodes == []


def test_malformed_files_skipped_and_idempotent(ctx):
    for s in scanners():
        a, b = s.scan(ctx), s.scan(ctx)
        assert [n.id for n in a.nodes] == [n.id for n in b.nodes]
        assert [e.id for e in a.edges] == [e.id for e in b.edges]
        for item in [*a.nodes, *a.edges, *a.code_facts]:
            assert item.source == f"scanner:{s.name}" and 0.6 <= item.confidence <= 0.95
    assert not any("bad" in n.id for n in by_name("config-compose").scan(ctx).nodes)
