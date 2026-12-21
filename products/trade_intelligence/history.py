"""Accumulate real daily port snapshots for Trade Intelligence.

The bundled baseline is parsed from real Paradip and Mangalore PDFs. Each run
appends that day's prints so the walk-forward window grows. Missing values stay
blank. Nothing is synthesized.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from engine.paths import ROOT

BASELINE_DIR = ROOT / "baselines" / "trade_intelligence"
BASELINE_FILE = BASELINE_DIR / "port_daily.csv"
KEEP_COLS = [
    "port", "obs_date", "cargo_t", "cargo_ly_t", "berthed", "anchorage",
    "occupancy_pct", "teu", "source_file", "held_on",
]


def history_dir(workdir: Path) -> Path:
    return Path(workdir) / "data" / "trade_intelligence" / "history"


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=KEEP_COLS)
    out = df.copy()
    if "port" not in out.columns and "port_id" in out.columns:
        out["port"] = out["port_id"]
    for col in KEEP_COLS:
        if col not in out.columns:
            out[col] = pd.NA
    out = out[KEEP_COLS]
    out["port"] = out["port"].astype(str).str.lower()
    out["obs_date"] = out["obs_date"].astype(str).str[:10]
    out = out[out["obs_date"].str.match(r"\d{4}-\d{2}-\d{2}", na=False)]
    return out


def load_baseline() -> pd.DataFrame:
    if not BASELINE_FILE.exists():
        return pd.DataFrame(columns=KEEP_COLS)
    return _normalize(pd.read_csv(BASELINE_FILE))


def load_store(hist: Path) -> pd.DataFrame:
    path = Path(hist) / "port_daily.csv"
    if not path.exists():
        return pd.DataFrame(columns=KEEP_COLS)
    return _normalize(pd.read_csv(path))


def seed_store(hist: Path) -> dict:
    hist = Path(hist)
    hist.mkdir(parents=True, exist_ok=True)
    store = load_store(hist)
    baseline = load_baseline()
    seeded = False
    if store.empty and len(baseline):
        baseline.to_csv(hist / "port_daily.csv", index=False)
        store = baseline
        seeded = True
    elif len(baseline):
        store = merge_rows(store, baseline)
        store.to_csv(hist / "port_daily.csv", index=False)
    return {
        "seeded": seeded or (not store.empty),
        "history_baseline": "real_port_daily_baseline",
        "baseline_dir": str(BASELINE_DIR),
        "rows_after_seed": int(len(store)),
        "dates_after_seed": int(store.obs_date.nunique()) if len(store) else 0,
    }


def merge_rows(existing: pd.DataFrame, incoming: pd.DataFrame) -> pd.DataFrame:
    a = _normalize(existing)
    b = _normalize(incoming)
    if a.empty:
        merged = b
    elif b.empty:
        merged = a
    else:
        merged = pd.concat([a, b], ignore_index=True)
    if merged.empty:
        return merged
    # Later rows win for the same port and observation date.
    merged = merged.sort_values(["port", "obs_date"]).drop_duplicates(["port", "obs_date"], keep="last")
    return merged.reset_index(drop=True)


def rows_from_fetched(fetched: dict) -> pd.DataFrame:
    rows = []
    for key in ("paradip", "mangalore"):
        for row in (fetched.get(key) or {}).get("rows") or []:
            item = dict(row)
            item["port"] = key
            rows.append(item)
    for key in ("jnpa", "chennai", "deendayal"):
        latest = (fetched.get(key) or {}).get("latest")
        if latest:
            item = dict(latest)
            item["port"] = key
            rows.append(item)
    return _normalize(pd.DataFrame(rows) if rows else pd.DataFrame(columns=KEEP_COLS))


def update_store(hist: Path, fetched: dict) -> tuple[pd.DataFrame, dict]:
    meta = seed_store(hist)
    store = load_store(hist)
    live = rows_from_fetched(fetched)
    merged = merge_rows(store, live)
    Path(hist).mkdir(parents=True, exist_ok=True)
    merged.to_csv(Path(hist) / "port_daily.csv", index=False)
    meta.update({
        "live_overlay": True,
        "live_rows": int(len(live)),
        "rows_after_overlay": int(len(merged)),
        "dates_after_overlay": int(merged.obs_date.nunique()) if len(merged) else 0,
        "first_obs_date": str(merged.obs_date.min()) if len(merged) else None,
        "last_obs_date": str(merged.obs_date.max()) if len(merged) else None,
    })
    return merged, meta
