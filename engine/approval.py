"""Human-in-the-loop approval metadata for report manifests."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

PENDING = "pending_review"
APPROVED = "approved"
ALLOWED = {PENDING, APPROVED}


def pending_fields() -> dict[str, Any]:
    return {
        "approval_status": PENDING,
        "approved_by": None,
        "reviewed_at": None,
    }


def approved_fields(approved_by: str, reviewed_at: str | None = None) -> dict[str, Any]:
    stamp = reviewed_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return {
        "approval_status": APPROVED,
        "approved_by": approved_by,
        "reviewed_at": stamp,
    }


def normalize(summary: dict | None) -> dict[str, Any]:
    summary = summary or {}
    status = summary.get("approval_status") or PENDING
    if status not in ALLOWED:
        status = PENDING
    return {
        "approval_status": status,
        "approved_by": summary.get("approved_by"),
        "reviewed_at": summary.get("reviewed_at"),
    }
