from datetime import datetime, timezone

import pytest

from constellation.workflows.loops.models import Schedule
from constellation.workflows.loops.schedule import next_run

T = datetime(2026, 12, 25, 9, 30, tzinfo=timezone.utc)  # a Friday


def at(schedule, after=T):
    return next_run(Schedule(**schedule), after, tz=timezone.utc)


def test_hours_daily_weekly():
    assert at({"every": "hours", "hours": 6}) == datetime(2026, 12, 25, 15, 30, tzinfo=timezone.utc)
    assert at({"every": "day", "at": "08:00"}) == datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)
    assert at({"every": "day", "at": "10:00"}) == datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
    assert at({"every": "week", "at": "08:00", "weekday": "mon"}) == datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
    assert at({"every": "week", "at": "09:30", "weekday": "fri"}).day == 1  # not "now": next week


@pytest.mark.parametrize("bad", [{"every": "hours"}, {"every": "hours", "hours": 0}, {"every": "day"},
                                 {"every": "day", "at": "25:00"}, {"every": "week", "at": "08:00"},
                                 {"every": "minute"}])
def test_incomplete_or_impossible_schedules_are_refused(bad):
    with pytest.raises(ValueError):
        Schedule(**bad)


def test_words():
    assert Schedule(every="day", at="08:00").words() == "daily at 08:00"
    assert Schedule(every="hours", hours=1).words() == "every hour"
    assert Schedule(every="week", at="08:00", weekday="mon").words() == "weekly on mon at 08:00"
