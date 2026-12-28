"""Chat tools for loops (scheduled agents). Planning one only stores a proposal; a person accepts the plan."""

from __future__ import annotations

from typing import Any

from constellation.shared.redaction import scrub, scrub_obj
from constellation.workflows.tools.catalog import STRING, in_chat, talking
from constellation.workflows.tools.models import ToolCall, ToolDef
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.proposal_tools import PENDING_NOTE

PLAN_FIELDS = ("loop_id", "delete", "name", "instruction", "application_ids", "schedule", "max_budget_usd")


def _loops(call: ToolCall) -> Any:
    if call.services.loops is None:
        raise ToolFailure("loops are not available on this server")
    return call.services.loops


def propose_loop(call: ToolCall) -> Any:
    loops = _loops(call)
    plan = scrub_obj({k: call.args[k] for k in PLAN_FIELDS if call.args.get(k) is not None})
    try:
        spec = loops.check_plan(call.services.graph, plan)
    except ValueError as exc:
        raise ToolFailure(str(exc)) from None
    if spec is not None:
        plan = {**plan, **spec.model_dump(exclude_none=True)}
        plan["schedule"] = spec.schedule.model_dump(exclude_none=True)
    shown = {"when": spec.schedule.words()} if spec else {"name": loops.get(plan["loop_id"]).name}
    proposal = call.services.proposals.create(chat_id=call.context.chat_id, kind="loop",
                                              payload={"spec": plan, **shown},
                                              reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


def list_loops(call: ToolCall) -> Any:
    return [{"loop_id": loop.id, "name": loop.name, "instruction": loop.instruction,
             "application_ids": loop.application_ids, "schedule": loop.schedule.words(), "enabled": loop.enabled,
             "last_status": loop.last_status} for loop in _loops(call).list()]


SCHEDULE = {"type": "object", "description": 'When to run, one of {"every": "hours", "hours": 6}, '
            '{"every": "day", "at": "08:00"}, {"every": "week", "weekday": "mon", "at": "08:00"}.',
            "properties": {"every": {"type": "string", "enum": ["hours", "day", "week"]}, "hours": {"type": "integer"},
                           "at": STRING, "weekday": STRING}}

TOOLS = [
    ToolDef("propose_loop", "Suggest a scheduled agent (a loop): what it does, for which applications, and when. "
            "Pass loop_id to change one, with delete=true to remove it. A person accepts the plan in the chat; "
            "nothing is scheduled before that.",
            {"name": STRING, "instruction": STRING, "application_ids": {"type": "array", "items": STRING},
             "schedule": SCHEDULE, "max_budget_usd": {"type": "number"}, "loop_id": STRING,
             "delete": {"type": "boolean"}, "reason": STRING}, ["reason"], False, propose_loop, talking),
    ToolDef("list_loops", "The scheduled agents that exist, with their schedule and last result.", {}, [], True,
            list_loops, in_chat),
]
