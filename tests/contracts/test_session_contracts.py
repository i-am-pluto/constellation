import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from constellation.sessions.models import (
    TERMINAL_STATES, AskAnswer, AskRequest, EventType, JobStatus, SessionEvent, StepStatus, can_move,
)

CONTRACTS = Path(__file__).resolve().parents[2] / "tasks" / "CONTRACTS.md"
BLOCK = re.compile(r"```json (\S+)\n(.*?)\n```", re.S)

# the transition table of CONTRACTS 8.2, written out independently of models.TRANSITIONS
TABLE = {
    ("queued", "running"), ("queued", "failed"),
    ("running", "waiting_for_user"), ("running", "completed"), ("running", "partial"),
    ("running", "failed"), ("running", "interrupted"),
    ("waiting_for_user", "running"), ("waiting_for_user", "interrupted"),
    ("interrupted", "running"),
    ("running", "idle"), ("idle", "running"), ("idle", "interrupted"), ("interrupted", "idle"),  # chat (T120)
}


def _blocks():
    text = CONTRACTS.read_text()
    sec = text[text.index("## 8. Sessions"):]
    return [(label, json.loads(body)) for label, body in BLOCK.findall(sec)]


def test_section_8_has_all_examples():
    labels = [l for l, _ in _blocks()]
    for t in EventType:
        assert f"event:{t.value}" in labels
    for l in ("sse:frame", "ask:input", "ask:output", "answer:body"):
        assert l in labels


@pytest.mark.parametrize("label,body", [b for b in _blocks() if b[0].startswith("event:")])
def test_event_examples_parse(label, body):
    ev = SessionEvent(seq=1, type=label.split(":")[1], payload=body)
    assert ev.type.value == label.split(":")[1]


def test_other_examples_parse():
    got = dict(_blocks())
    frame = SessionEvent(**got["sse:frame"])
    assert frame.type is EventType.STATE
    assert AskRequest(**got["ask:input"]).kind.value == "privacy_grant"
    assert AskAnswer(**got["ask:output"]).action == "accept"
    assert AskAnswer(**got["answer:body"]).action == "edit"


def test_can_move_matches_table():
    for a in JobStatus:
        for b in JobStatus:
            assert can_move(a, b) == ((a.value, b.value) in TABLE), (a, b)
    assert can_move("queued", "running")
    assert not any(can_move(t, b) for t in TERMINAL_STATES for b in JobStatus)


def test_states_and_terminals():
    assert {s.value for s in JobStatus} == {
        "queued", "running", "waiting_for_user", "completed", "partial", "failed", "interrupted", "idle"}
    assert TERMINAL_STATES == {JobStatus.COMPLETED, JobStatus.PARTIAL, JobStatus.FAILED}
    assert {s.value for s in StepStatus} == {"pending", "running", "succeeded", "failed", "skipped"}


def test_unknown_event_type_rejected():
    with pytest.raises(ValidationError):
        SessionEvent(seq=1, type="bogus", payload={})


def test_payload_validated_per_type():
    with pytest.raises(ValidationError):
        SessionEvent(seq=1, type="question", payload={"kind": "free_text", "text": "x"})  # no question_id
    with pytest.raises(ValidationError):
        SessionEvent(seq=1, type="state", payload={"status": "succeeded"})  # old word
    with pytest.raises(ValidationError):
        SessionEvent(seq=1, type="message", payload={"role": "user", "text": "x"})
    with pytest.raises(ValidationError):
        SessionEvent(seq=0, type="state", payload={"status": "running"})


def test_ask_request_rules():
    with pytest.raises(ValidationError):
        AskRequest(kind="bogus", text="x")
    with pytest.raises(ValidationError):
        AskRequest(kind="privacy_grant", text="x")
    with pytest.raises(ValidationError):
        AskRequest(kind="confirm_fact", text="x")
    assert AskRequest(kind="free_text", text="Who owns this?").proposed == {}
