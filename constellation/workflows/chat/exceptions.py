"""Why a chat turn or a proposal decision is refused."""

from __future__ import annotations

from constellation.workflows.chat.models import Proposal


class ProposalNotFound(LookupError):
    pass


class ProposalClosed(RuntimeError):
    """The proposal was already decided."""

    def __init__(self, proposal: Proposal) -> None:
        super().__init__(f"{proposal.id} is already {proposal.status}")
        self.proposal = proposal


class TurnInProgress(Exception):
    pass
