from datetime import datetime, timezone

from constellation.ui.web.words import ago, sure

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def test_ago():
    assert ago("2026-12-26 11:59", NOW) == "just now"
    assert ago("2026-12-26 09:00", NOW) == "3 hours ago"
    assert ago("2026-12-25 11:00", NOW) == "yesterday"
    assert ago("2026-12-18 12:00", NOW) == "8 days ago"
    assert ago(datetime(2026, 9, 1, tzinfo=timezone.utc), NOW) == "1 Sep 2026"
    assert ago(None, NOW) == "never" and ago("-", NOW) == "never"


def test_sure():
    assert [sure(c) for c in (1.0, 0.8, 0.4)] == ["sure", "fairly sure", "not confirmed"]
