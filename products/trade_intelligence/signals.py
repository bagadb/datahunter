"""Forward-looking Trade Intelligence calls and walk-forward backtest.

Uses only real daily port prints. Each past call sees that day's queue and the
previous day's queue, then scores the next day's queue. Sample size is the
exact number of real next-day pairs available. Nothing is synthesized.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

CALL_CONGESTED = "Likely more congested / delays next"
CALL_EASING = "Likely easing / normal"
CALL_MIXED = "Watch / mixed"

# Same operational thresholds as the daily Port Pulse board.
ELEVATED_ANCHORAGE = 4
CONGESTED_ANCHORAGE = 8


def _num(x):
    try:
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return np.nan
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def call_from_queue(today_anch, prev_anch) -> str:
    today = _num(today_anch)
    prev = _num(prev_anch)
    if pd.isna(today) or pd.isna(prev):
        return CALL_MIXED
    delta = today - prev
    if delta > 0 and today >= ELEVATED_ANCHORAGE:
        return CALL_CONGESTED
    if delta < 0 and today < CONGESTED_ANCHORAGE:
        return CALL_EASING
    return CALL_MIXED


def outcome_from_queue(today_anch, next_anch) -> str | None:
    today = _num(today_anch)
    nxt = _num(next_anch)
    if pd.isna(today) or pd.isna(nxt) or nxt == today:
        return None
    return CALL_CONGESTED if nxt > today else CALL_EASING


def _port_series(history: pd.DataFrame, port: str) -> pd.DataFrame:
    if history is None or history.empty:
        return pd.DataFrame()
    d = history[history.port.astype(str).str.lower() == port].copy()
    if d.empty:
        return d
    d["obs_date"] = d["obs_date"].astype(str).str[:10]
    d = d.sort_values("obs_date").drop_duplicates("obs_date", keep="last")
    d["anchorage"] = pd.to_numeric(d["anchorage"], errors="coerce")
    d["cargo_t"] = pd.to_numeric(d["cargo_t"], errors="coerce")
    d["berthed"] = pd.to_numeric(d["berthed"], errors="coerce")
    return d.reset_index(drop=True)


def _leading(row, prev) -> str:
    bits = []
    if pd.notna(row.get("anchorage")):
        bits.append(f"{int(row['anchorage'])} ships waiting")
        if prev is not None and pd.notna(prev.get("anchorage")):
            delta = int(row["anchorage"] - prev["anchorage"])
            bits.append(f"queue {delta:+d} vs previous print")
    if pd.notna(row.get("cargo_t")):
        bits.append(f"cargo {row['cargo_t']:,.0f} t")
        if prev is not None and pd.notna(prev.get("cargo_t")) and prev.get("cargo_t"):
            chg = (row["cargo_t"] / prev["cargo_t"] - 1) * 100
            bits.append(f"cargo {chg:+.1f}% vs previous print")
    if pd.notna(row.get("berthed")):
        bits.append(f"{int(row['berthed'])} ships at berth")
    return "; ".join(bits) if bits else "not enough queue data for a directional call"


def backtest_port(history: pd.DataFrame, port: str) -> dict:
    series = _port_series(history, port)
    rows = []
    if len(series) >= 3:
        for i in range(1, len(series) - 1):
            prev, today, nxt = series.iloc[i - 1], series.iloc[i], series.iloc[i + 1]
            call = call_from_queue(today.anchorage, prev.anchorage)
            outcome = outcome_from_queue(today.anchorage, nxt.anchorage)
            scored = call != CALL_MIXED and outcome is not None
            correct = bool(scored and call == outcome)
            rows.append({
                "port": port,
                "decision_date": today.obs_date,
                "call": call,
                "leading_signal": _leading(today, prev),
                "next_date": nxt.obs_date,
                "next_anchorage": None if pd.isna(nxt.anchorage) else float(nxt.anchorage),
                "today_anchorage": None if pd.isna(today.anchorage) else float(today.anchorage),
                "outcome": outcome or "Queue unchanged or n/a",
                "scored": scored,
                "correct": correct if scored else None,
                "verdict": ("Right" if correct else "Wrong") if scored else "Not scored",
            })
    scored_rows = [r for r in rows if r["scored"]]
    n = len(scored_rows)
    correct = sum(1 for r in scored_rows if r["correct"])
    congested = [r for r in scored_rows if r["call"] == CALL_CONGESTED]
    easing = [r for r in scored_rows if r["call"] == CALL_EASING]
    return {
        "port": port,
        "prints": int(len(series)),
        "first_date": None if series.empty else str(series.obs_date.iloc[0]),
        "last_date": None if series.empty else str(series.obs_date.iloc[-1]),
        "decision_rows": rows,
        "calls": n,
        "correct": correct,
        "hit_rate_pct": None if not n else round(100.0 * correct / n, 1),
        "congested_calls": len(congested),
        "congested_correct": sum(1 for r in congested if r["correct"]),
        "easing_calls": len(easing),
        "easing_correct": sum(1 for r in easing if r["correct"]),
        "mixed_or_unscored": int(len(rows) - n),
    }


def today_calls(history: pd.DataFrame, latest_table: pd.DataFrame | None = None) -> list[dict]:
    calls = []
    ports = []
    if history is not None and len(history):
        ports = sorted(history.port.astype(str).str.lower().unique())
    if latest_table is not None and len(latest_table):
        for pid in latest_table.port_id.tolist():
            if pid not in ports:
                ports.append(pid)
    per_port = {}
    for port in ports:
        bt = backtest_port(history, port)
        per_port[port] = bt
        series = _port_series(history, port)
        latest_row = None
        if latest_table is not None and len(latest_table):
            hit = latest_table[latest_table.port_id == port]
            if len(hit):
                latest_row = hit.iloc[0]
        if series.empty and latest_row is None:
            continue
        if len(series):
            today = series.iloc[-1]
            prev = series.iloc[-2] if len(series) >= 2 else None
            call = call_from_queue(today.anchorage, None if prev is None else prev.anchorage)
            leading = _leading(today, prev)
            obs = str(today.obs_date)
            name = port
        else:
            call = CALL_MIXED
            leading = "only one daily print is stored, so there is no prior queue to compare"
            obs = str(latest_row.obs_date) if latest_row is not None else None
            name = str(latest_row.port) if latest_row is not None else port
        display = {
            "paradip": "Paradip",
            "mangalore": "New Mangalore",
            "jnpa": "JNPA",
            "chennai": "Chennai",
            "deendayal": "Deendayal",
        }.get(port, name)
        calls.append({
            "port_id": port,
            "port": display,
            "obs_date": obs,
            "call": call,
            "leading_signal": leading,
            "hit_rate_pct": bt.get("hit_rate_pct"),
            "calls_tested": bt.get("calls"),
            "status": None if latest_row is None else latest_row.status,
        })
    # Cargo / industrial context calls when monthly prints exist only as latest month.
    return calls


def run_backtest(history: pd.DataFrame, latest_table: pd.DataFrame | None = None, context: dict | None = None) -> dict:
    history = history if history is not None else pd.DataFrame()
    ports = ["paradip", "mangalore", "jnpa", "chennai", "deendayal"]
    per_port = [backtest_port(history, p) for p in ports]
    scored = []
    for p in per_port:
        scored.extend([r for r in p["decision_rows"] if r["scored"]])
    n = len(scored)
    correct = sum(1 for r in scored if r["correct"])
    dates = sorted({str(d)[:10] for d in history.obs_date.tolist()}) if len(history) else []
    hits = [r for r in scored if r["correct"]]
    misses = [r for r in scored if not r["correct"]]
    examples = []
    if hits:
        examples.append(hits[-1])
    if misses:
        examples.append(misses[-1])
    context = context or {}
    notes = [
        "Coal and steel sources currently publish only the latest monthly header in this pipeline, so they are context, not a scored monthly backtest.",
        "Grid-India is a daily file listing, not a port-queue history.",
        "JNPA, Chennai and Deendayal usually contribute one print per run; their history grows as daily snapshots accumulate.",
    ]
    return {
        "ok": True,
        "rule": {
            "name": "Queue-momentum rule",
            "plain": (
                "If a port's waiting-ship queue grew since the previous print and at least 4 ships are waiting, "
                "the call is likely more congested next. If the queue shrank and fewer than 8 ships are waiting, "
                "the call is likely easing. Otherwise the call is watch / mixed."
            ),
            "outcome": "The next available print's anchorage queue: longer means more congested, shorter means easing.",
            "no_look_ahead": "Each past call uses only that day's queue and the previous print. The next day is the outcome.",
        },
        "backtest_span": {
            "first_date": dates[0] if dates else None,
            "last_date": dates[-1] if dates else None,
            "n_dates": len(dates),
            "n_prints": int(len(history)),
            "ports_with_history": [p["port"] for p in per_port if p["prints"]],
        },
        "overall": {
            "calls": n,
            "correct": correct,
            "hit_rate_pct": None if not n else round(100.0 * correct / n, 1),
            "note": (
                f"Scored on {n} real next-day queue pairs"
                + (f" from {dates[0]} to {dates[-1]}" if dates else "")
                + ". This is a short window; treat the hit rate as a first check, not a long-run proof."
            ),
        },
        "per_port": [
            {k: v for k, v in p.items() if k != "decision_rows"} | {"n_examples": len(p["decision_rows"])}
            for p in per_port
        ],
        "hits_and_misses": (hits[-4:] + misses[-4:])[:8],
        "examples": examples,
        "today": {"calls": today_calls(history, latest_table)},
        "context": {
            "coal_month": context.get("coal_month"),
            "steel_month": context.get("steel_month"),
            "grid_file": context.get("grid_file"),
        },
        "limits": notes,
        "data_notes": {
            "source": "Real Paradip daily traffic reports and New Mangalore daily vessel positions, plus any later daily snapshots stored by the pipeline.",
            "never_synthesized": True,
        },
    }


def write_backtest(result: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n")
