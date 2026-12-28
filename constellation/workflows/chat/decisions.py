"""Apply a proposal a person accepted: write the graph fact, answer the question, or call the vendor's tool."""

from __future__ import annotations

from typing import Any

from constellation.graph.links import service as links
from constellation.integrations.directories import service as directories
from constellation.workflows.chat.models import Proposal
from constellation.integrations.connectors import catalog
from constellation.graph.model.models import user_source
from constellation.workflows.questions.models import Answer
from constellation.shared.redaction import scrub
from constellation.integrations.vendors import client, service as vendor_service


async def decide(services: Any, proposal_id: str, action: str, value: Any, *, by: str) -> Proposal:
    """Record the decision (once; ProposalClosed otherwise), then apply an accepted proposal and store the
    outcome as `applied` or `failed`. `services` is the ToolServices the tools use."""
    proposal = services.proposals.decide(proposal_id, action, value, by)
    if proposal.status == "rejected":
        return proposal
    try:
        ok, outcome = await _apply(services, proposal, by)
    except Exception as exc:  # a bad spec or a closed question: the card shows why
        ok, outcome = False, {"error": scrub(f"{type(exc).__name__}: {exc}")[:500]}
    return services.proposals.finish(proposal.id, "applied" if ok else "failed", outcome)


async def _apply(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    """Carry out the proposal by its kind; anything without its own kind is a vendor write."""
    apply = _APPLIERS.get(proposal.kind, _call_vendor_tool)
    return await apply(services, proposal, by)


async def _apply_graph_change(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    p = proposal.payload
    fact = services.graph.upsert_user_fact(p["kind"], p["spec"], by=by)
    return True, {"id": fact.id}


async def _apply_answer(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    p = proposal.payload
    question, _ = services.questions.answer(Answer(question_id=p["question_id"], action=p["action"],
                                                   value=p.get("value"), answered_by=by))
    return True, {"question_id": question.id, "status": question.status.value}


async def _apply_link(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    s = proposal.payload["spec"]
    node_id = links.add_link(services.graph, s["from_app"], s["to_app"], s["kind"], s["name"],
                             how=s.get("how", ""), evidence_from=s.get("evidence_from"),
                             evidence_to=s.get("evidence_to"), source=user_source(by), confidence=1.0, locked=True)
    return True, {"id": node_id}


async def _apply_directory(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    s = proposal.payload["spec"]
    vendor = await directories.add(services.graph, services.vendors, s["name"], s.get("location", ""),
                                   app_ids=s.get("app_ids"), guide=s.get("guide", ""), by=by)
    return True, {"vendor_id": vendor.id, "status": str(vendor.status)}


async def _apply_vendor(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    entry = catalog.catalog_entry(proposal.payload["catalog_id"])  # only ever a catalog entry, never an arbitrary source
    vendor = await vendor_service.add(services.vendors, subtype=entry["id"], **{k: entry[k] for k in
                                      ("source", "kind", "name", "ref", "subdir", "categories")})
    return True, {"vendor_id": vendor.id, "status": str(vendor.status)}


async def _apply_loop(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    return True, services.loops.apply_plan(services.graph, proposal.payload["spec"], proposal.chat_id)


async def _call_vendor_tool(services: Any, proposal: Proposal, by: str) -> tuple[bool, dict[str, Any]]:
    p = proposal.payload
    result = await client.call_tool(p["vendor_id"], p["server"], p["tool"], p.get("args") or {},
                                    services.vendors.database_url)
    return result.ok, result.model_dump()


_APPLIERS = {"graph_change": _apply_graph_change, "answer": _apply_answer, "link": _apply_link,
             "directory": _apply_directory, "vendor": _apply_vendor, "loop": _apply_loop}
