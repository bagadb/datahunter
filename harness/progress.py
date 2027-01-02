"""In-memory live progress for running reports."""
from __future__ import annotations

import threading
from typing import Any

from harness.clock import iso

_LOCK = threading.Lock()
_STATE: dict[int, dict[str, Any]] = {}


def start(run_id: int, product: str, message: str) -> None:
    with _LOCK:
        _STATE[run_id] = {
            "run_id": run_id,
            "product": product,
            "stage": "starting",
            "message": message,
            "pct": 4,
            "updated_at": iso(),
            "done": False,
            "log_tail": [],
        }


def update(run_id: int, *, stage: str, message: str, pct: int, line: str | None = None) -> None:
    with _LOCK:
        row = _STATE.setdefault(run_id, {"run_id": run_id, "log_tail": []})
        row.update({"stage": stage, "message": message, "pct": pct, "updated_at": iso(), "done": False})
        if line:
            tail = list(row.get("log_tail") or [])
            tail.append(line)
            row["log_tail"] = tail[-80:]


def finish(run_id: int, *, status: str, message: str) -> None:
    with _LOCK:
        row = _STATE.setdefault(run_id, {"run_id": run_id, "log_tail": []})
        row.update({
            "stage": status,
            "message": message,
            "pct": 100,
            "updated_at": iso(),
            "done": True,
            "status": status,
        })


def snapshot(run_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _STATE.get(run_id)
        return dict(row) if row else None
