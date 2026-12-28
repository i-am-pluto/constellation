"""Built-in agent definitions. Later agents are added by inserting a definition (POST /api/agents)."""

from __future__ import annotations

from constellation.agents.runs.models import AgentDef
from constellation.agents.runs.store import AgentStore

ONBOARDING = AgentDef(
    id="agent:onboarding",
    name="Onboarding",
    description="Infers fuzzy facts (purpose, probable owners) about an application after deterministic scans.",
    system_prompt=(
        "You onboard an application into the graph. Deterministic scanner facts are authoritative. "
        "Infer only fuzzy facts (what a service is for, probable owners) at lower confidence, record them "
        "with source model:<id>, and propose questions for anything missing or uncertain. "
        "Read private sources only when the user has opted in for that source."
    ),
    max_turns=20,
    max_budget_usd=2.0,
)

BUILTINS: list[AgentDef] = [ONBOARDING]


def ensure_builtins(store: AgentStore) -> None:
    """Insert built-in definitions that are missing; never overwrite edited ones."""
    for d in BUILTINS:
        store.insert_def_if_absent(d)
