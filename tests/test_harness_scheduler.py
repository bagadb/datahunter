from datetime import datetime, timedelta, timezone

from harness.db import HarnessDB
from harness.scheduler import SKIP_REASON, Scheduler, decide_due_slot, slot_for

IST = timezone(timedelta(hours=5, minutes=30))


def test_skip_when_harness_started_after_slot():
    now = datetime(2027, 1, 2, 8, 5, tzinfo=IST)
    started = datetime(2027, 1, 2, 8, 0, tzinfo=IST)
    decision = decide_due_slot(
        now=now, hhmm="07:00", started_at=started, already_recorded=False, enabled=True
    )
    assert decision["action"] == "skip"
    assert "not caught up" in decision["reason"]
    assert decision["reason"] == SKIP_REASON


def test_run_when_harness_was_already_up_at_slot():
    now = datetime(2027, 1, 2, 7, 0, 20, tzinfo=IST)
    started = datetime(2027, 1, 2, 6, 50, tzinfo=IST)
    decision = decide_due_slot(
        now=now, hhmm="07:00", started_at=started, already_recorded=False, enabled=True
    )
    assert decision["action"] == "run"


def test_no_decision_before_slot_or_when_already_recorded():
    now = datetime(2027, 1, 2, 6, 59, tzinfo=IST)
    started = datetime(2027, 1, 2, 6, 0, tzinfo=IST)
    assert decide_due_slot(now=now, hhmm="07:00", started_at=started, already_recorded=False) is None
    later = datetime(2027, 1, 2, 7, 1, tzinfo=IST)
    assert decide_due_slot(now=later, hhmm="07:00", started_at=started, already_recorded=True) is None


def test_scheduler_records_skip_and_does_not_run(tmp_path):
    db = HarnessDB(tmp_path / "harness.sqlite")
    ran = []
    started = datetime(2027, 1, 2, 9, 0, tzinfo=IST)
    clock = lambda: datetime(2027, 1, 2, 9, 1, tzinfo=IST)
    sched = Scheduler(db, started_at=started, runner=lambda product, trigger: ran.append(product), clock=clock)
    decisions = sched.tick()
    assert ran == []
    assert decisions
    assert all(d["action"] == "skip" for d in decisions)
    events = db.list_schedule_events()
    assert events
    assert events[0]["outcome"] == "skipped"
    assert "not running" in events[0]["reason"]
    # A second tick must not catch up or duplicate the skip.
    again = sched.tick()
    assert again == []
    db.close()


def test_slot_for_uses_configured_time():
    now = datetime(2027, 1, 2, 12, 0, tzinfo=IST)
    slot = slot_for(now, "07:30")
    assert slot.hour == 7 and slot.minute == 30
