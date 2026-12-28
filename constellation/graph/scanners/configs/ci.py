"""CI scanners (GitLab CI, GitHub Actions): jobs -> code_facts, environments -> Deployments."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.scanners.configs.builder import EXPLICIT, WEAK_EXPLICIT, Builder, application_for
from constellation.graph.scanners.configs.config_scanner import ConfigScanner, load_yaml
from constellation.graph.scanners.configs.naming import slug

TEST_CMD = re.compile(
    r"\b(pytest|py\.test|tox|nox|npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+test|go\s+test|cargo\s+test|"
    r"make\s+test|mvn\b.*\b(?:test|verify)|(?:\./)?gradlew?\s+(?:\S+\s+)*test)\b"
)
GITLAB_RESERVED = {"stages", "variables", "default", "include", "workflow", "image", "services",
                   "before_script", "after_script", "cache", "pages_defaults"}


def _lines(script: Any) -> list[str]:
    if isinstance(script, str):
        return [script]
    out: list[str] = []
    for item in script or []:
        out += _lines(item) if isinstance(item, (list, str)) else []
    return out


def _env_name(env: Any) -> str | None:
    if isinstance(env, str):
        return env
    if isinstance(env, dict) and env.get("name"):
        return str(env["name"])
    return None


def _record(b: Builder, ctx, rel: str, provider: str, job: str, stage: str | None, env: str | None,
            script: list[str]) -> None:
    test_cmds = [s.strip() for s in script if TEST_CMD.search(s)]
    deploy = env is not None or "deploy" in job.lower() or (stage or "").lower() == "deploy"
    b.fact(ctx.repo_id, "ci_job", f"{provider}:{job}", rel,
           {"provider": provider, "job": job, "stage": stage, "environment": env, "deploy": deploy,
            "test_commands": test_cmds}, EXPLICIT)
    for i, cmd in enumerate(test_cmds):
        b.fact(ctx.repo_id, "ci_test_command", f"{provider}:{job}:{i}", rel,
               {"provider": provider, "job": job, "command": cmd}, EXPLICIT)
    if env:
        dep = b.node(NodeType.DEPLOYMENT, f"{slug(ctx.name)}:env:{slug(env)}", f"{ctx.name} {env}",
                     {"kind": "ci-environment", "environment": env, "provider": provider, "deploy_job": job,
                      "path": rel}, EXPLICIT)
        app = application_for(b, ctx, ctx.name, conf=WEAK_EXPLICIT)  # which app a CI env deploys is a guess
        b.edge(EdgeType.DEPLOYED_AS, app, dep, WEAK_EXPLICIT)


class GitLabCIScanner(ConfigScanner):
    name = "config-gitlab-ci"

    @staticmethod
    def matches(rel: str) -> bool:
        return PurePosixPath(rel).name == ".gitlab-ci.yml"

    def parse(self, ctx, rel, text, b: Builder) -> None:
        doc = load_yaml(text)
        if not isinstance(doc, dict):
            return
        for job, body in doc.items():
            if not isinstance(body, dict) or str(job).startswith(".") or job in GITLAB_RESERVED:
                continue
            if not any(k in body for k in ("script", "trigger", "extends", "run")):
                continue
            script = _lines(body.get("before_script")) + _lines(body.get("script"))
            _record(b, ctx, rel, "gitlab", str(job), body.get("stage"), _env_name(body.get("environment")), script)


class GitHubActionsScanner(ConfigScanner):
    name = "config-github-actions"

    @staticmethod
    def matches(rel: str) -> bool:
        p = PurePosixPath(rel)
        return p.parent.as_posix().endswith(".github/workflows") and p.suffix in (".yml", ".yaml")

    def parse(self, ctx, rel, text, b: Builder) -> None:
        doc = load_yaml(text)
        jobs = doc.get("jobs") if isinstance(doc, dict) else None
        if not isinstance(jobs, dict):
            return
        for job, body in jobs.items():
            if not isinstance(body, dict):
                continue
            script = [s["run"] for s in body.get("steps") or [] if isinstance(s, dict) and isinstance(s.get("run"), str)]
            script = [ln for s in script for ln in s.splitlines()]
            _record(b, ctx, rel, "github", str(job), None, _env_name(body.get("environment")), script)
