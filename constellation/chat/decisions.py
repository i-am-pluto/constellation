"""Apply a proposal a person accepted: write the graph fact, answer the question, or call the vendor's tool."""

from __future__ import annotations

from typing import Any

from constellation import directories, links
from constellation.chat.proposals import Proposal
from constellation.connectors import catalog
from constellation.graph.models import user_source
from constellation.questions.models import Answer
from constellation.redaction import scrub
from constellation.vendors import client
from constellation.vendors import service as vendor_service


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
    p = proposal.payload
    if proposal.kind == "graph_change":
        fact = services.graph.upsert_user_fact(p["kind"], p["spec"], by=by)
        return True, {"id": fact.id}
    if proposal.kind == "answer":
        question, _ = services.questions.answer(Answer(question_id=p["question_id"], action=p["action"],
                                                       value=p.get("value"), answered_by=by))
        return True, {"question_id": question.id, "status": question.status.value}
    if proposal.kind == "link":
        s = p["spec"]
        node_id = links.add_link(services.graph, s["from_app"], s["to_app"], s["kind"], s["name"],
                                 how=s.get("how", ""), evidence_from=s.get("evidence_from"),
                                 evidence_to=s.get("evidence_to"), source=user_source(by), confidence=1.0, locked=True)
        return True, {"id": node_id}
    if proposal.kind == "directory":
        s = p["spec"]
        vendor = await directories.add(services.graph, services.vendors, s["name"], s.get("location", ""),
                                       app_ids=s.get("app_ids"), guide=s.get("guide", ""), by=by)
        return True, {"vendor_id": vendor.id, "status": str(vendor.status)}
    if proposal.kind == "vendor":
        entry = catalog.catalog_entry(p["catalog_id"])  # only ever a catalog entry, never an arbitrary source
        vendor = await vendor_service.add(services.vendors, subtype=entry["id"], **{k: entry[k] for k in
                                          ("source", "kind", "name", "ref", "subdir", "categories")})
        return True, {"vendor_id": vendor.id, "status": str(vendor.status)}
    if proposal.kind == "loop":
        return True, services.loops.apply_plan(services.graph, p["spec"], proposal.chat_id)
    result = await client.call_tool(p["vendor_id"], p["server"], p["tool"], p.get("args") or {},
                                    services.vendors.database_url)
    return result.ok, result.model_dump()
