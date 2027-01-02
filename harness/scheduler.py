"""Built-in scheduler. Missed slots are skipped; they are never caught up."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from harness.clock import IST, iso, now_ist
from harness.config_store import load_product_config
from harness.db import HarnessDB
from engine.product import list_products

SKIP_REASON = (
    "Skipped because this PC or the harness was not running at the scheduled time. "
    "Missed runs are not caught up."
)


def parse_hhmm(value: str) -> tuple[int, int]:
    parts = (value or "07:00").strip().split(":")
    hour = int(parts[0])
    minute = int(parts[1]) if len(parts) > 1 else 0
    return hour, minute


def slot_for(day: datetime, hhmm: str) -> datetime:
    hour, minute = parse_hhmm(hhmm)
    local = day.astimezone(IST) if day.tzinfo else day.replace(tzinfo=IST)
    return local.replace(hour=hour, minute=minute, second=0, microsecond=0)


def next_slot(now: datetime, hhmm: str, enabled: bool = True) -> datetime | None:
    if not enabled:
        return None
    today = slot_for(now, hhmm)
    if now < today:
        return today
    return today + timedelta(days=1)


def decide_due_slot(
    *,
    now: datetime,
    hhmm: str,
    started_at: datetime,
    already_recorded: bool,
    enabled: bool = True,
) -> dict[str, Any] | None:
    """Return a skip/run decision for today's slot, or None if nothing is due.

    If the harness process started after the slot, the run is skipped.
    Catch-up is never performed.
    """
    if not enabled or already_recorded:
        return None
    slot = slot_for(now, hhmm)
    if now < slot:
        return None
    started = started_at.astimezone(IST) if started_at.tzinfo else started_at.replace(tzinfo=IST)
    due = iso(slot)
    if started > slot:
        return {"action": "skip", "due_at": due, "reason": SKIP_REASON}
    return {"action": "run", "due_at": due, "reason": "Harness was running at the scheduled time."}


class Scheduler:
    def __init__(
        self,
        db: HarnessDB,
        started_at: datetime | None = None,
        runner: Callable[[str, str], Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.db = db
        self.started_at = started_at or now_ist()
        self.runner = runner
        self.clock = clock or now_ist

    def tick(self) -> list[dict[str, Any]]:
        now = self.clock()
        self.db.set("last_heartbeat", iso(now))
        decisions = []
        for product in list_products():
            cfg = load_product_config(self.db, product)
            due = slot_for(now, cfg.get("schedule_time") or "07:00")
            recorded = self.db.schedule_event_for(product, iso(due)) is not None
            decision = decide_due_slot(
                now=now,
                hhmm=cfg.get("schedule_time") or "07:00",
                started_at=self.started_at,
                already_recorded=recorded,
                enabled=bool(cfg.get("schedule_enabled", True)),
            )
            if not decision:
                continue
            if decision["action"] == "skip":
                event_id = self.db.record_schedule_event(
                    product, decision["due_at"], "skipped", decision["reason"]
                )
                decisions.append({**decision, "product": product, "event_id": event_id})
                continue
            run_id = None
            if self.runner:
                run_id = self.runner(product, "schedule")
            event_id = self.db.record_schedule_event(
                product, decision["due_at"], "started", decision["reason"], run_id=run_id
            )
            decisions.append({**decision, "product": product, "event_id": event_id, "run_id": run_id})
        return decisions
