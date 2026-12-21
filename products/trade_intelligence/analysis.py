"""Deterministic Port Pulse metrics. Missing inputs stay NaN / n/a."""
from __future__ import annotations

import math

import pandas as pd

from engine.analytics.helpers import pct_change
from engine.validation.framework import CheckResult
from products.trade_intelligence.history import history_dir, update_store
from products.trade_intelligence.signals import run_backtest, write_backtest


def _nan(x):
    if x is None or x == "":
        return float("nan")
    try:
        v = float(x)
    except (TypeError, ValueError):
        return float("nan")
    return v


def _status(row: dict, th: dict) -> str:
    anch = _nan(row.get("anchorage"))
    occ = _nan(row.get("occupancy_pct"))
    drop = _nan(row.get("cargo_vs_baseline_pct"))
    if pd.isna(anch) and pd.isna(occ) and pd.isna(row.get("cargo_t")) and pd.isna(row.get("berthed")):
        return "n/a"
    congested = False
    elevated = False
    if not pd.isna(anch):
        if anch >= th["congested_anchorage"]:
            congested = True
        elif anch >= th["elevated_anchorage"]:
            elevated = True
    if not pd.isna(occ):
        if occ >= th["congested_occupancy_pct"]:
            congested = True
        elif occ >= th["elevated_occupancy_pct"]:
            elevated = True
    if not pd.isna(drop) and drop <= th["throughput_drop_pct"]:
        elevated = True
    if congested:
        return "CONGESTED"
    if elevated:
        return "ELEVATED"
    # Need at least one operational metric before calling a port NORMAL.
    if pd.isna(anch) and pd.isna(occ) and pd.isna(row.get("berthed")):
        return "n/a"
    return "NORMAL"


def _occupancy(berthed, typical) -> float:
    b, t = _nan(berthed), _nan(typical)
    if pd.isna(b) or pd.isna(t) or t <= 0:
        return float("nan")
    return max(0.0, min(100.0, 100.0 * b / t))


def _baseline(values: list[float]) -> float:
    clean = [v for v in values if not pd.isna(v)]
    if len(clean) < 2:
        return float("nan")
    # Prior observations only: exclude the latest point.
    prior = clean[1:]
    if not prior:
        return float("nan")
    return float(sum(prior) / len(prior))


def run(ctx, fetched: dict) -> dict:
    th = ctx.config["thresholds"]
    ports_cfg = {p["id"]: p for p in ctx.config["ports"]}
    typical = {
        "paradip": th["paradip_typical_berths"],
        "mangalore": th["mangalore_typical_berths"],
        "jnpa": th["jnpa_typical_berths"],
        "chennai": th["chennai_typical_berths"],
        "deendayal": float("nan"),
    }

    history_rows = []
    for key in ("paradip", "mangalore"):
        for row in (fetched.get(key) or {}).get("rows") or []:
            history_rows.append(row)

    latest_map = {}
    paradip_rows = (fetched.get("paradip") or {}).get("rows") or []
    mangalore_rows = (fetched.get("mangalore") or {}).get("rows") or []
    latest_map["paradip"] = paradip_rows[0] if paradip_rows else None
    latest_map["mangalore"] = mangalore_rows[0] if mangalore_rows else None
    latest_map["jnpa"] = (fetched.get("jnpa") or {}).get("latest")
    latest_map["chennai"] = (fetched.get("chennai") or {}).get("latest")
    latest_map["deendayal"] = (fetched.get("deendayal") or {}).get("latest")

    table_rows = []
    for pid, meta in ports_cfg.items():
        src = latest_map.get(pid) or {}
        cargo = _nan(src.get("cargo_t"))
        berthed = _nan(src.get("berthed"))
        anch = _nan(src.get("anchorage"))
        occ = _nan(src.get("yard_occupancy_pct"))
        if pd.isna(occ):
            occ = _occupancy(berthed, typical.get(pid))
        baseline = float("nan")
        if pid == "paradip":
            baseline = _baseline([_nan(r.get("cargo_t")) for r in paradip_rows])
            ly = _nan(src.get("cargo_ly_t"))
            vs_ly = pct_change(cargo, ly)
        elif pid == "mangalore":
            baseline = _baseline([_nan(r.get("cargo_t")) for r in mangalore_rows])
            vs_ly = float("nan")
        else:
            vs_ly = float("nan")
        vs_base = pct_change(cargo, baseline)
        row = {
            "port_id": pid,
            "port": meta["name"],
            "locode": meta["locode"],
            "obs_date": src.get("obs_date"),
            "cargo_t": cargo,
            "cargo_baseline_t": baseline,
            "cargo_vs_baseline_pct": vs_base,
            "cargo_ly_t": _nan(src.get("cargo_ly_t")),
            "cargo_vs_ly_pct": vs_ly,
            "teu": _nan(src.get("teu")),
            "berthed": berthed,
            "anchorage": anch,
            "occupancy_pct": occ,
            "berthing_lists": _nan(src.get("berthing_lists")),
            "source": src.get("source_url") or src.get("archive"),
        }
        row["status"] = _status(row, th)
        table_rows.append(row)

    table = pd.DataFrame(table_rows)
    scored = table[table["status"].isin(["CONGESTED", "ELEVATED", "NORMAL"])]
    counts = {
        "CONGESTED": int((table.status == "CONGESTED").sum()),
        "ELEVATED": int((table.status == "ELEVATED").sum()),
        "NORMAL": int((table.status == "NORMAL").sum()),
        "n/a": int((table.status == "n/a").sum()),
        "ports": int(len(table)),
        "scored": int(len(scored)),
    }

    # Composite: start at 50, add throughput momentum, subtract congestion.
    parts = []
    for r in table.itertuples():
        if r.status == "n/a":
            continue
        score = 50.0
        if not pd.isna(r.cargo_vs_baseline_pct):
            score += max(-25.0, min(25.0, float(r.cargo_vs_baseline_pct) / 2.0))
        elif not pd.isna(r.cargo_vs_ly_pct):
            score += max(-25.0, min(25.0, float(r.cargo_vs_ly_pct) / 2.0))
        if r.status == "CONGESTED":
            score -= 20.0
        elif r.status == "ELEVATED":
            score -= 8.0
        parts.append(max(0.0, min(100.0, score)))
    pulse = float(sum(parts) / len(parts)) if len(parts) >= int(th["pulse_min_ports"]) else float("nan")

    cargo_vals = [float(x) for x in table.cargo_t.tolist() if not pd.isna(x)]
    total_cargo = float(sum(cargo_vals)) if cargo_vals else float("nan")

    observations = []
    for r in table.itertuples():
        for metric, value in (
            ("cargo_t", r.cargo_t),
            ("anchorage", r.anchorage),
            ("berthed", r.berthed),
            ("occupancy_pct", r.occupancy_pct),
        ):
            if pd.isna(value):
                continue
            observations.append({
                "product": ctx.product,
                "obs_date": ctx.run_id,
                "source": r.port_id,
                "entity": r.locode,
                "metric": metric,
                "value": float(value),
            })

    context = {
        "coal_month": (fetched.get("coal") or {}).get("month"),
        "steel_month": (fetched.get("steel") or {}).get("month"),
        "grid_file": (fetched.get("grid") or {}).get("latest_file"),
    }
    hist_dir = history_dir(ctx.workdir)
    stored, hist_meta = update_store(hist_dir, fetched)
    ctx.freshness.record(
        "trade_history",
        endpoint=hist_meta.get("baseline_dir"),
        last_updated=hist_meta.get("last_obs_date"),
        ok=bool(hist_meta.get("rows_after_overlay")),
        history_baseline=hist_meta.get("history_baseline"),
        live_overlay=True,
        rows_after_overlay=hist_meta.get("rows_after_overlay"),
        fetch_status="baseline_plus_daily_snapshots",
    )
    backtest = run_backtest(stored, latest_table=table, context=context)
    summary = {
        "pulse_index": None if pd.isna(pulse) else round(pulse, 1),
        "total_cargo_t": None if pd.isna(total_cargo) else round(total_cargo, 1),
        "counts": counts,
        "ports": table.to_dict(orient="records"),
        "context": context,
        "history": history_rows,
        "history_store": hist_meta,
        "backtest": backtest,
        "forward_calls": (backtest.get("today") or {}).get("calls") or [],
    }
    display = table.copy()
    for col in (
        "cargo_t", "cargo_baseline_t", "cargo_vs_baseline_pct", "cargo_ly_t", "cargo_vs_ly_pct",
        "teu", "berthed", "anchorage", "occupancy_pct", "berthing_lists",
    ):
        display[col] = display[col].map(lambda x: "n/a" if pd.isna(x) else x)
    display["obs_date"] = display["obs_date"].map(lambda x: "n/a" if x is None or (isinstance(x, float) and pd.isna(x)) else x)
    display.to_csv(ctx.output_dir / "port_pulse.csv", index=False)
    if history_rows:
        pd.DataFrame(history_rows).to_csv(ctx.output_dir / "port_history.csv", index=False)
    else:
        pd.DataFrame(columns=["port", "obs_date", "cargo_t", "berthed", "anchorage"]).to_csv(
            ctx.output_dir / "port_history.csv", index=False
        )
    stored.to_csv(ctx.output_dir / "port_daily_history.csv", index=False)
    write_backtest(backtest, ctx.output_dir / "signals_and_backtest.json")
    calls = (backtest.get("today") or {}).get("calls") or []
    if calls:
        pd.DataFrame(calls).to_csv(ctx.output_dir / "forward_calls.csv", index=False)
    return {
        "table": table,
        "backtest": backtest,
        "history_store": stored,
        "counts": counts,
        "pulse": pulse,
        "total_cargo": total_cargo,
        "context": context,
        "history": pd.DataFrame(history_rows) if history_rows else pd.DataFrame(),
        "summary": summary,
        "observations": observations,
        "fetched": fetched,
    }


def validate(ctx, analysis) -> list[CheckResult]:
    table = analysis["table"]
    checks = [
        CheckResult("five configured ports present", len(table) == 5, f"rows={len(table)}"),
        CheckResult(
            "status values are allowed",
            set(table.status) <= {"CONGESTED", "ELEVATED", "NORMAL", "n/a"},
            str(sorted(set(table.status))),
        ),
        CheckResult(
            "missing cargo is NaN not zero-filled",
            not ((table.cargo_t == 0) & table.source.isna()).any(),
            "zero cargo only allowed when a source printed zero",
        ),
    ]
    return checks
