"""Layer 3: questions for the gaps, and a permission question for each private vendor the run left out."""

from __future__ import annotations

import asyncio
from typing import Any

from constellation.graph.model.service import GraphService
from constellation.workflows.onboarding.job_progress import JobProgress
from constellation.workflows.questions.models import Question
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.models import Job
from constellation.workflows.tools.models import ToolServices


def _vendor_name(vendors: Any, vendor_id: str) -> str:
    if vendors is None:
        return vendor_id
    try:
        return vendors.get(vendor_id).name
    except Exception:
        return vendor_id


def _grant_question(vendor_id: str, group: str, name: str | None = None) -> Question:
    label = name or vendor_id
    return Question(id=f"grant:{vendor_id}", group=group, subject_id=vendor_id,
                    text=f"May agents read conversations in {label} to learn about applications?",
                    proposed={"grant": vendor_id}, confidence=0.0)


def generate_questions(graph: GraphService, vendors: Any, denied: list[str], app_id: str) -> dict[str, Any]:
    """Regenerate the derived questions and add the permission questions; returns the step counts."""
    added = vendors.list() if vendors is not None else []
    service = QuestionService(graph)
    open_questions = service.regenerate(added)
    grants = [_grant_question(vendor_id, f"{app_id}/privacy", _vendor_name(vendors, vendor_id))
              for vendor_id in denied]
    service.add_if_new(grants)
    groups: dict[str, int] = {}
    for q in open_questions:
        groups[q.group] = groups.get(q.group, 0) + 1
    return {"questions": len(open_questions) + len(grants), "privacy_questions": len(grants), "groups": groups}


class QuestionLayer:
    def __init__(self, graph: GraphService, services: ToolServices, progress: JobProgress) -> None:
        self.graph, self.services, self.progress = graph, services, progress

    async def run(self, job: Job) -> bool:
        step = self.progress.begin(job, "layer3_questions")
        needs_grant = job.params.get("needs_grant", [])
        try:
            counts = await asyncio.to_thread(generate_questions, self.graph, self.services.vendors, needs_grant,
                                             job.params["app_id"])
        except Exception as exc:
            self.progress.end(job, step, "failed", error=f"{type(exc).__name__}: {exc}")
            return False
        self.progress.end(job, step, "succeeded", counts)
        return True
