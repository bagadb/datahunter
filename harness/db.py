"""SQLite persistence for harness config, runs, scheduler events, and publishes."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from harness.clock import iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_config (
  product TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product TEXT NOT NULL,
  run_date TEXT NOT NULL,
  trigger TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  elapsed_s REAL,
  summary_json TEXT,
  log_path TEXT,
  error TEXT,
  approval_status TEXT,
  approved_by TEXT,
  reviewed_at TEXT,
  reject_reason TEXT
);
CREATE TABLE IF NOT EXISTS schedule_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product TEXT NOT NULL,
  due_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  outcome TEXT NOT NULL,
  reason TEXT NOT NULL,
  run_id INTEGER
);
CREATE TABLE IF NOT EXISTS publishes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product TEXT NOT NULL,
  run_id INTEGER,
  run_date TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  url TEXT,
  detail TEXT
);
"""


class HarnessDB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            cols = {row[1] for row in self._conn.execute("PRAGMA table_info(publishes)").fetchall()}
            if "commit_sha" not in cols:
                self._conn.execute("ALTER TABLE publishes ADD COLUMN commit_sha TEXT")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def save_config(self, product: str, payload: dict[str, Any]) -> dict[str, Any]:
        stamp = iso()
        blob = json.dumps(payload, indent=2)
        with self._lock:
            self._conn.execute(
                """INSERT INTO report_config(product, payload, updated_at) VALUES(?, ?, ?)
                   ON CONFLICT(product) DO UPDATE SET payload = excluded.payload, updated_at = excluded.updated_at""",
                (product, blob, stamp),
            )
            self._conn.commit()
        return payload

    def load_config(self, product: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT payload FROM report_config WHERE product = ?", (product,)).fetchone()
        if not row:
            return None
        return json.loads(row["payload"])

    def insert_run(self, product: str, run_date: str, trigger: str, status: str = "running") -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO runs(product, run_date, trigger, status, started_at, approval_status)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                (product, run_date, trigger, status, iso(), "pending_review"),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_run(self, run_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [run_id]
        with self._lock:
            self._conn.execute(f"UPDATE runs SET {cols} WHERE id = ?", values)
            self._conn.commit()

    def get_run(self, run_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(self, product: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if product:
                rows = self._conn.execute(
                    "SELECT * FROM runs WHERE product = ? ORDER BY id DESC LIMIT ?",
                    (product, limit),
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def latest_run(self, product: str) -> dict[str, Any] | None:
        rows = self.list_runs(product, limit=1)
        return rows[0] if rows else None

    def record_schedule_event(
        self,
        product: str,
        due_at: str,
        outcome: str,
        reason: str,
        run_id: int | None = None,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO schedule_events(product, due_at, recorded_at, outcome, reason, run_id)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                (product, due_at, iso(), outcome, reason, run_id),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def schedule_event_for(self, product: str, due_at: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM schedule_events WHERE product = ? AND due_at = ? ORDER BY id DESC LIMIT 1",
                (product, due_at),
            ).fetchone()
        return dict(row) if row else None

    def list_schedule_events(self, product: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            if product:
                rows = self._conn.execute(
                    "SELECT * FROM schedule_events WHERE product = ? ORDER BY id DESC LIMIT ?",
                    (product, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM schedule_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def insert_publish(self, product: str, run_id: int | None, run_date: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO publishes(product, run_id, run_date, started_at, status)
                   VALUES(?, ?, ?, ?, ?)""",
                (product, run_id, run_date, iso(), "running"),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_publish(self, publish_id: int, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [publish_id]
        with self._lock:
            self._conn.execute(f"UPDATE publishes SET {cols} WHERE id = ?", values)
            self._conn.commit()

    def list_publishes(self, product: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            if product:
                rows = self._conn.execute(
                    "SELECT * FROM publishes WHERE product = ? ORDER BY id DESC LIMIT ?",
                    (product, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM publishes ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def latest_publish(self, product: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if product:
                row = self._conn.execute(
                    "SELECT * FROM publishes WHERE product = ? ORDER BY id DESC LIMIT 1",
                    (product,),
                ).fetchone()
            else:
                row = self._conn.execute("SELECT * FROM publishes ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None
