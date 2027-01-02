"""Asia/Kolkata clock helpers. Tests can freeze time through now_ist()."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST)


def iso(dt: datetime | None = None) -> str:
    stamp = dt or now_ist()
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=IST)
    return stamp.replace(microsecond=0).isoformat()
