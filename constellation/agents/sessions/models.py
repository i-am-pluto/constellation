"""Jobs and chats, and the events they append: the states a job moves through and the payload of each event type."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    IDLE = "idle"  # chat only: between turns, never terminal


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class EventType(StrEnum):
    STATE = "state"
    LAYER = "layer"
    MESSAGE = "message"
    TOOL = "tool"
    QUESTION = "question"
    ANSWER = "answer"
    GRAPH_CHANGE = "graph_change"
    ERROR = "error"
    USER_MESSAGE = "user_message"
    TURN = "turn"
    MESSAGE_DELTA = "message_delta"  # chat: a piece of the reply while it is written
    PROPOSAL = "proposal"  # chat: a change the agent suggests; a person decides on its card
    PROPOSAL_DECIDED = "proposal_decided"


class AskKind(StrEnum):
    CONFIRM_FACT = "confirm_fact"
    FREE_TEXT = "free_text"
    PRIVACY_GRANT = "privacy_grant"


class ErrorCode(StrEnum):
    NO_MODEL_CREDENTIALS = "no_model_credentials"
    PATH_OUTSIDE_REPOS = "path_outside_repos"
    SESSION_NOT_FOUND = "session_not_found"
    QUESTION_CLOSED = "question_closed"


TERMINAL_STATES = frozenset({JobStatus.COMPLETED, JobStatus.PARTIAL, JobStatus.FAILED})

# who may move which state to which (CONTRACTS 8.2); terminal states have no exits
TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.FAILED}),
    JobStatus.RUNNING: frozenset({JobStatus.COMPLETED, JobStatus.PARTIAL, JobStatus.FAILED, JobStatus.INTERRUPTED,
                                  JobStatus.IDLE}),
    JobStatus.INTERRUPTED: frozenset({JobStatus.RUNNING, JobStatus.IDLE}),
    JobStatus.IDLE: frozenset({JobStatus.RUNNING, JobStatus.INTERRUPTED}),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.PARTIAL: frozenset(),
    JobStatus.FAILED: frozenset(),
}


def can_move(a: JobStatus | str, b: JobStatus | str) -> bool:
    return JobStatus(b) in TRANSITIONS[JobStatus(a)]


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StatePayload(_Payload):
    status: JobStatus


class LayerPayload(_Payload):
    name: str
    status: StepStatus
    counts: dict[str, Any] = Field(default_factory=dict)


class MessagePayload(_Payload):
    role: Literal["agent"]
    text: str
    focus: str | None = None  # chat: node id the UI should focus (show_in_graph)
    code: str | None = None  # chat: "no_model_access" when the turn could not run


class ToolPayload(_Payload):
    name: str
    summary: str  # summary only, never raw tool output


class QuestionPayload(_Payload):
    question_id: str
    kind: AskKind
    text: str
    proposed: dict[str, Any] = Field(default_factory=dict)
    target_id: str | None = None


class AnswerPayload(_Payload):
    question_id: str
    action: Literal["accept", "reject", "edit"]
    value: dict[str, Any] | str | None = None


class GraphChangePayload(_Payload):
    action: str
    target_kind: str  # node | edge
    target_id: str
    source: str
    confidence: float = Field(ge=0.0, le=1.0)


class ErrorPayload(_Payload):
    code: str
    message: str


class UserMessagePayload(_Payload):
    text: str


class TurnPayload(_Payload):
    state: Literal["start", "end"]
    n: int = Field(ge=1)


class MessageDeltaPayload(_Payload):
    text: str


class ProposalPayload(_Payload):
    id: str
    kind: str
    payload: dict[str, Any]
    reason: str = ""


class ProposalDecidedPayload(_Payload):
    id: str
    status: str
    outcome: dict[str, Any] | None = None


PAYLOAD_MODELS: dict[EventType, type[BaseModel]] = {
    EventType.STATE: StatePayload,
    EventType.LAYER: LayerPayload,
    EventType.MESSAGE: MessagePayload,
    EventType.TOOL: ToolPayload,
    EventType.QUESTION: QuestionPayload,
    EventType.ANSWER: AnswerPayload,
    EventType.GRAPH_CHANGE: GraphChangePayload,
    EventType.ERROR: ErrorPayload,
    EventType.USER_MESSAGE: UserMessagePayload,
    EventType.TURN: TurnPayload,
    EventType.MESSAGE_DELTA: MessageDeltaPayload,
    EventType.PROPOSAL: ProposalPayload,
    EventType.PROPOSAL_DECIDED: ProposalDecidedPayload,
}


class SessionEvent(BaseModel):
    """One row of job_events. `payload` is validated against the model for `type`."""

    seq: int = Field(ge=1)
    type: EventType
    payload: dict[str, Any]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _check_payload(self) -> "SessionEvent":
        PAYLOAD_MODELS[self.type].model_validate(self.payload)
        return self


class Step(BaseModel):
    name: str
    status: str = "pending"  # pending | running | succeeded | failed | skipped
    counts: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_code: str | None = None  # for example no_model_credentials
    started_at: datetime | None = None
    finished_at: datetime | None = None


class Job(BaseModel):
    id: str
    kind: str = "onboard"
    status: str  # queued | running | completed | partial | failed | interrupted; chats: idle | running
    subject_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    steps: list[Step] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
