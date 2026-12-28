"""Ids pass through the redacting event log, so they must never look like a phone or account number."""

import uuid

from constellation.shared.redaction import new_id
from constellation.shared.redaction import scrub


def test_an_all_digit_random_id_is_not_redacted(monkeypatch):
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=0x12345678901212345678901234567890))
    for prefix in ("proposal:", "loop-", "report-"):
        made = new_id(prefix)
        assert scrub(made) == made and scrub(f"see {made}.") == f"see {made}."
