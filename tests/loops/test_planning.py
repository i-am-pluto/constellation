import asyncio

import psycopg
import pytest

from constellation.workflows.chat import decisions
from constellation.workflows.loops.store import LoopStore
from constellation.workflows.tools.models import RunContext, ToolCall
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.catalog import tools_for

SPEC = {"name": "Error watch", "instruction": "Report errors in the logs.", "application_ids": ["application:notes"],
        "schedule": {"every": "day", "at": "08:00"}}


@pytest.fixture
def env(chat_env):
    with psycopg.connect(chat_env["db_url"], autocommit=True) as c:
        c.execute("TRUNCATE loops CASCADE")
    chat_env["graph"].upsert_user_fact("node", {"id": "application:notes", "type": "application", "name": "notes"},
                                       by="t")
    chat_env["loops"] = chat_env["services"].loops = LoopStore(chat_env["db_url"])
    return chat_env


def call(env, name, args, **context):
    context = RunContext(run_id="r", chat_id="chat:1", **context)
    tool = next(t for t in tools_for(context) if t.name == name)
    return tool.handler(ToolCall(env["services"], context, args))


def decide(env, proposal_id, action="accept", value=None):
    return asyncio.run(decisions.decide(env["services"], proposal_id, action, value, by="t"))


def test_nothing_is_scheduled_until_the_plan_is_accepted(env):
    pid = call(env, "propose_loop", {**SPEC, "reason": "asked"})["proposal_id"]
    assert env["loops"].list() == []
    assert decide(env, pid).status == "applied"
    [loop] = env["loops"].list()
    assert (loop.name, loop.chat_id, loop.enabled) == ("Error watch", "chat:1", True)
    assert loop.next_run_at is not None
    assert call(env, "list_loops", {})[0]["schedule"] == "daily at 08:00"


def test_change_and_delete_are_proposals_too(env):
    decide(env, call(env, "propose_loop", {**SPEC, "reason": "r"})["proposal_id"])
    [loop] = env["loops"].list()
    change = call(env, "propose_loop", {**SPEC, "loop_id": loop.id, "name": "Errors", "reason": "r"})
    assert env["loops"].get(loop.id).name == "Error watch"
    decide(env, change["proposal_id"])
    assert env["loops"].get(loop.id).name == "Errors"
    decide(env, call(env, "propose_loop", {"loop_id": loop.id, "delete": True, "reason": "r"})["proposal_id"])
    assert env["loops"].list() == []


@pytest.mark.parametrize("bad", [{"application_ids": []}, {"application_ids": ["application:ghost"]},
                                 {"schedule": {"every": "day"}}, {"instruction": " "}])
def test_a_bad_plan_is_refused_while_the_agent_can_still_fix_it(env, bad):
    with pytest.raises(ToolFailure):
        call(env, "propose_loop", {**SPEC, **bad, "reason": "r"})


def test_an_edited_plan_is_validated_again(env):
    pid = call(env, "propose_loop", {**SPEC, "reason": "r"})["proposal_id"]
    done = decide(env, pid, "edit", {**SPEC, "schedule": {"every": "hours"}})
    assert done.status == "failed" and env["loops"].list() == []


def test_a_loop_run_gets_no_tool_that_starts_things(env):
    names = {t.name for t in tools_for(RunContext(run_id="r", chat_id="chat:1", loop_id="loop:1"))}
    assert {"propose_graph_change", "propose_vendor_action", "load_connection"} <= names
    assert not names & {"start_scan", "propose_loop", "show_in_graph", "record_model_fact"}
