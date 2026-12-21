"""SQLite historical observations and run metadata with idempotent upserts."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
  product TEXT NOT NULL,
  obs_date TEXT NOT NULL,
  source TEXT NOT NULL,
  entity TEXT NOT NULL,
  metric TEXT NOT NULL,
  value REAL,
  value_text TEXT,
  unit TEXT,
  fetched_at TEXT,
  PRIMARY KEY (product, obs_date, source, entity, metric)
);
CREATE TABLE IF NOT EXISTS runs (
  product TEXT NOT NULL,
  run_date TEXT NOT NULL,
  mode TEXT NOT NULL,
  status TEXT,
  git_sha TEXT,
  code_version TEXT,
  started_at TEXT,
  finished_at TEXT,
  summary_json TEXT,
  PRIMARY KEY (product, run_date, mode)
);
CREATE TABLE IF NOT EXISTS source_freshness (
  product TEXT NOT NULL,
  run_date TEXT NOT NULL,
  source TEXT NOT NULL,
  last_updated TEXT,
  endpoint TEXT,
  ok INTEGER,
  detail_json TEXT,
  PRIMARY KEY (product, run_date, source)
);
CREATE TABLE IF NOT EXISTS alerts (
  product TEXT NOT NULL,
  run_date TEXT NOT NULL,
  alert_key TEXT NOT NULL,
  channel TEXT NOT NULL,
  payload TEXT,
  sent_at TEXT,
  status TEXT,
  PRIMARY KEY (product, run_date, alert_key, channel)
);
"""


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def upsert_observation(
        self,
        product: str,
        obs_date: str,
        source: str,
        entity: str,
        metric: str,
        value: float | None = None,
        value_text: str | None = None,
        unit: str | None = None,
        fetched_at: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO observations (product, obs_date, source, entity, metric, value, value_text, unit, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product, obs_date, source, entity, metric) DO UPDATE SET
              value=excluded.value,
              value_text=excluded.value_text,
              unit=excluded.unit,
              fetched_at=excluded.fetched_at
            """,
            (product, obs_date, source, entity, metric, value, value_text, unit, fetched_at),
        )

    def upsert_observations(self, rows: Iterable[dict]) -> int:
        n = 0
        for row in rows:
            self.upsert_observation(**row)
            n += 1
        self.conn.commit()
        return n

    def count_observations(self, product: str, obs_date: str | None = None) -> int:
        if obs_date:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM observations WHERE product=? AND obs_date=?",
                (product, obs_date),
            )
        else:
            cur = self.conn.execute("SELECT COUNT(*) FROM observations WHERE product=?", (product,))
        return int(cur.fetchone()[0])

    def upsert_run(self, product: str, run_date: str, mode: str, **fields: Any) -> None:
        self.conn.execute(
            """
            INSERT INTO runs (product, run_date, mode, status, git_sha, code_version, started_at, finished_at, summary_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product, run_date, mode) DO UPDATE SET
              status=excluded.status,
              git_sha=excluded.git_sha,
              code_version=excluded.code_version,
              started_at=excluded.started_at,
              finished_at=excluded.finished_at,
              summary_json=excluded.summary_json
            """,
            (
                product,
                run_date,
                mode,
                fields.get("status"),
                fields.get("git_sha"),
                fields.get("code_version"),
                fields.get("started_at"),
                fields.get("finished_at"),
                json.dumps(fields.get("summary") or {}, default=str),
            ),
        )
        self.conn.commit()

    def get_run(self, product: str, run_date: str, mode: str) -> dict | None:
        cur = self.conn.execute(
            "SELECT * FROM runs WHERE product=? AND run_date=? AND mode=?",
            (product, run_date, mode),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def count_runs(self, product: str, run_date: str) -> int:
        cur = self.conn.execute(
            "SELECT COUNT(*) FROM runs WHERE product=? AND run_date=?",
            (product, run_date),
        )
        return int(cur.fetchone()[0])

    def upsert_freshness(self, product: str, run_date: str, source: str, row: dict) -> None:
        self.conn.execute(
            """
            INSERT INTO source_freshness (product, run_date, source, last_updated, endpoint, ok, detail_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product, run_date, source) DO UPDATE SET
              last_updated=excluded.last_updated,
              endpoint=excluded.endpoint,
              ok=excluded.ok,
              detail_json=excluded.detail_json
            """,
            (
                product,
                run_date,
                source,
                row.get("last_updated"),
                row.get("endpoint"),
                1 if row.get("ok") else 0,
                json.dumps(row, default=str),
            ),
        )
        self.conn.commit()

    def record_alert(self, product: str, run_date: str, alert_key: str, channel: str, payload: str, sent_at: str, status: str) -> bool:
        """Insert an alert row. Returns False if this alert was already recorded (idempotent)."""
        cur = self.conn.execute(
            "SELECT 1 FROM alerts WHERE product=? AND run_date=? AND alert_key=? AND channel=?",
            (product, run_date, alert_key, channel),
        )
        if cur.fetchone():
            return False
        self.conn.execute(
            """
            INSERT INTO alerts (product, run_date, alert_key, channel, payload, sent_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (product, run_date, alert_key, channel, payload, sent_at, status),
        )
        self.conn.commit()
        return True

    def alert_exists(self, product: str, run_date: str, alert_key: str, channel: str) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM alerts WHERE product=? AND run_date=? AND alert_key=? AND channel=?",
            (product, run_date, alert_key, channel),
        )
        return cur.fetchone() is not None
