"""Checking and applying a loop plan. The agent's proposal and the person's decision go through the same check."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from constellation.loops.store import LoopSpec


def check_plan(graph: Any, loops: Any, plan: dict[str, Any]) -> LoopSpec | None:
    """The validated spec, or None for a deletion. ValueError says what is wrong with the plan."""
    loop_id = plan.get("loop_id")
    if loop_id and loops.get(loop_id) is None:
        raise ValueError(f"no loop {loop_id!r}")
    if plan.get("delete"):
        if not loop_id:
            raise ValueError("delete needs loop_id")
        return None
    try:
        spec = LoopSpec(**plan)
    except ValidationError as exc:
        error = exc.errors()[0]
        raise ValueError(f"{'.'.join(map(str, error['loc']))}: {error['msg']}") from None
    for app_id in spec.application_ids:
        node = graph.get_node(app_id)
        if node is None or node.type != "application":
            raise ValueError(f"{app_id!r} is not an application in the graph")
    return spec


def apply_plan(graph: Any, loops: Any, plan: dict[str, Any], chat_id: str | None) -> dict[str, Any]:
    spec = check_plan(graph, loops, plan)
    if spec is None:
        loops.delete(plan["loop_id"])
        return {"deleted": plan["loop_id"]}
    if plan.get("loop_id"):
        return {"id": loops.update(plan["loop_id"], spec).id}
    return {"id": loops.create(spec, chat_id).id}
