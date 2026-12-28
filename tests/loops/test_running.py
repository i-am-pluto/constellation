import asyncio
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from constellation.agent.run.store import AgentStore
from constellation.agent.harness.models import RunEvent, RunResult
from constellation.workflows.loops.runner import LoopRunner
from constellation.workflows.loops.scheduler import Scheduler
from constellation.workflows.loops.models import LoopSpec
from constellation.workflows.loops.store import LoopStore

NOW = datetime.now(timezone.utc)


class Harness:
    """Replies `output`; when `reads` it also reports one successful vendor tool call."""

    name = "fake"

    def __init__(self):
        self.output, self.reads, self.ok, self.requests = "## Errors\nnone new", True, True, []

    async def run(self, request, on_event=None):
        self.requests.append(request)
        if self.reads:
            await on_event(RunEvent(kind="tool_use", data={"id": "1", "server": "docker-logs",
                                                           "tool": "container_logs"}))
            await on_event(RunEvent(kind="tool_result", data={"tool_use_id": "1", "is_error": False, "text": "x"}))
        if not self.ok:
            return RunResult(ok=False, error="model unavailable", error_code="harness_failed")
        return RunResult(ok=True, output=self.output, turns=1)


@pytest.fixture
def env(chat_env):
    with psycopg.connect(chat_env["db_url"], autocommit=True) as c:
        c.execute("TRUNCATE loops CASCADE")
    for app in ("notes", "hub"):
        chat_env["graph"].upsert_user_fact("node", {"id": f"application:{app}", "type": "application", "name": app},
                                           by="t")
    loops = chat_env["services"].loops = LoopStore(chat_env["db_url"])
    chat = chat_env["jobs"].create(kind="chat", subject_id=None, params={"title": "t"}, layers=(), status="idle")
    harness = Harness()
    runner = LoopRunner(graph=chat_env["graph"], loops=loops, runtime=harness, services=chat_env["services"],
                        tokens=chat_env["runner"].tokens, base_url="http://x",
                        agents=AgentStore(chat_env["db_url"]), events=chat_env["events"])
    spec = LoopSpec(name="Error watch", instruction="Report errors.", schedule={"every": "hours", "hours": 1},
                    application_ids=["application:notes", "application:hub"])
    return {**chat_env, "loops": loops, "harness": harness, "loop": loops.create(spec, chat.id),
            "scheduler": Scheduler(loops, runner), "chat": chat.id}


def due(env, ago=timedelta(days=3)):
    with psycopg.connect(env["db_url"], autocommit=True) as c:
        c.execute("UPDATE loops SET next_run_at = %s", (NOW - ago,))


def test_one_run_per_application_and_missed_runs_happen_once(env):
    due(env)
    asyncio.run(env["scheduler"].tick())
    asyncio.run(env["scheduler"].tick())
    assert len(env["harness"].requests) == 2  # two applications, once, though 72 hourly runs were missed
    reports = env["loops"].reports(env["loop"].id)
    assert {r.application_id for r in reports} == {"application:notes", "application:hub"}
    assert {r.status for r in reports} == {"ok"} and "docker-logs/container_logs" in reports[0].markdown
    loop = env["loops"].get(env["loop"].id)
    assert loop.running is False and loop.next_run_at > NOW and loop.last_status == "ok"
    messages = [e.payload["text"] for e in env["events"].list_after(env["chat"], 0) if e.type.value == "message"]
    assert len(messages) == 1 and f"/loops/{loop.id}" in messages[0]


def test_an_unattended_run_has_no_write_tool_and_sees_the_last_report(env):
    due(env)
    asyncio.run(env["scheduler"].tick())
    env["harness"].output = "second"
    due(env)
    asyncio.run(env["scheduler"].tick())
    first, last = env["harness"].requests[0], env["harness"].requests[-1]
    assert ("constellation", "start_scan") not in first.allowed_tools and not first.resume
    assert "none new" not in first.prompt and "none new" in last.prompt


def test_reading_nothing_is_never_reported_as_fine(env):
    env["harness"].reads, env["harness"].output = False, "No errors found."
    due(env)
    asyncio.run(env["scheduler"].tick())
    report = env["loops"].reports(env["loop"].id)[0]
    assert report.status == "no_data" and "Nothing was read" in report.markdown.splitlines()[0]
    assert env["loops"].get(env["loop"].id).last_status == "no_data"


def test_a_failed_run_is_recorded_as_failed_and_secrets_are_redacted(env):
    env["harness"].ok = False
    due(env)
    asyncio.run(env["scheduler"].tick())
    assert {r.status for r in env["loops"].reports(env["loop"].id)} == {"failed"}
    env["harness"].ok, env["harness"].output = True, "password=hunter2"
    due(env)
    asyncio.run(env["scheduler"].tick())
    assert "hunter2" not in env["loops"].reports(env["loop"].id)[0].markdown


def test_paused_loops_wait_and_a_running_loop_is_not_claimed_twice(env):
    due(env)
    env["loops"].set_enabled(env["loop"].id, False)
    asyncio.run(env["scheduler"].tick())
    assert env["harness"].requests == []
    assert env["loops"].claim(env["loop"].id) is not None
    assert env["loops"].claim(env["loop"].id) is None  # already running


def test_a_run_cut_off_by_a_restart_is_recorded_and_runs_again_later(env):
    env["loops"].claim(env["loop"].id)
    env["scheduler"].recover()
    loop = env["loops"].get(env["loop"].id)
    assert loop.running is False and loop.last_status == "failed"
    assert "restart" in env["loops"].reports(loop.id)[0].markdown
