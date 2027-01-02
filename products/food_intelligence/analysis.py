"""Deterministic calculations, pressure scores, lead-lag, charts, and product validation."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from engine.validation.framework import CheckResult, require_columns, require_min_rows
from products.food_intelligence import analysis_core as core
from products.food_intelligence import history
from products.food_intelligence.chart import make_chart
from products.food_intelligence.signals import run_backtest, write_backtest


def _counts(table: pd.DataFrame) -> dict:
    counts = {k: int((table.signal == k).sum()) for k in ["WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"]}
    counts["EASING_base_effect"] = int(table.easing_but_rising.sum()) if "easing_but_rising" in table else 0
    counts["WATCH_yoy_driven"] = int(table.watch_but_falling.sum()) if "watch_but_falling" in table else 0
    counts["total"] = int(len(table))
    return counts


def run(ctx, fetched):
    today = ctx.run_date
    commodities = fetched["commodities"]
    nat_raw, states = fetched["nat_raw"], fetched["states"]
    nat = core.national_mandi(nat_raw, states) if not nat_raw.empty else nat_raw
    have = nat.dropna(subset=["price"]) if not nat.empty else nat
    mandi_ym = (today.year, today.month)
    if not have.empty:
        latest = have.ym.max()
        mandi_ym = (int(latest // 100), int(latest % 100))

    cpi, headline, cpi_ym = fetched["cpi"], fetched["headline"], fetched["cpi_ym"]
    weights = fetched["weights"]
    rain_anom, monsoon = core.rainfall_context(fetched["rain"])
    dgi = fetched["dgi"]
    partial = mandi_ym == (today.year, today.month)
    cur_ym = today.year * 100 + today.month
    table = core.pressure_table(nat, cpi, weights, cpi_ym, mandi_ym, states, commodities, dgi, partial=partial)
    ll = core.lead_lag(nat, cpi)

    hist_dir = history.history_dir(ctx.workdir)
    seed_meta = history.ensure_history_store(
        hist_dir,
        fixtures=ctx.offline_fixtures,
        min_months=history.MIN_PAIRS,
    )
    hist_meta = {"ok": False, **seed_meta}
    ctx_df = pd.DataFrame()
    if cpi_ym and not nat.empty:
        try:
            as_of = cpi_ym[0] * 100 + cpi_ym[1]
            nat_h, cpi_h = history.load_store(hist_dir)
            live_closed = 0
            if nat is not None and len(nat) and "ym" in nat.columns:
                live_closed = int(nat.loc[nat.ym < cur_ym, "ym"].nunique())
            nat_h, cpi_h = history.update_store(hist_dir, nat_h, cpi_h, nat, cpi, cur_ym)
            seed_meta["live_overlay"] = True
            seed_meta["live_overlay_months"] = live_closed
            seed_meta["months_after_overlay"] = history.history_month_count(nat_h, cpi_h)
            ctx.freshness.record(
                "food_history",
                endpoint=seed_meta.get("baseline_dir"),
                last_updated=history.ym_label(int(nat_h.ym.max())) if "ym" in nat_h.columns and len(nat_h) else None,
                ok=seed_meta["months_after_overlay"] >= history.MIN_PAIRS,
                history_baseline=seed_meta.get("history_baseline"),
                live_overlay=True,
                live_overlay_months=live_closed,
                months_before_seed=seed_meta.get("months_before_seed"),
                months_after_seed=seed_meta.get("months_after_seed"),
                months_after_overlay=seed_meta.get("months_after_overlay"),
                seeded=seed_meta.get("seeded"),
                fetch_status="baseline_plus_live_overlay" if seed_meta.get("seeded") else "local_store_plus_live_overlay",
            )
            closed_max = int(nat_h.ym.max()) if "ym" in nat_h.columns and len(nat_h) else int((nat_h.year * 100 + nat_h.month).max())
            table = core.add_coverage(table, history.typical_states(nat_h, closed_max))
            sig_hist = history.replay_signals(nat_h, weights, closed_max, commodities)
            tm = history.trailing_metrics(sig_hist, nat_h, cpi_h, as_of, commodities)
            sp = history.speed_tags(nat_h, cpi_h, as_of, commodities)
            table = table.merge(tm, on="commodity", how="left").merge(sp, on="commodity", how="left")
            ctx_df, ctx_meta = history.signal_context(sig_hist, cpi_h, as_of)
            trail_window = tm.trail_window.iloc[0] if len(tm) and "trail_window" in tm else None
            hist_meta = {"ok": True, "as_of_cpi_month": history.ym_label(as_of), "window_months": history.WINDOW,
                         "min_pairs": history.MIN_PAIRS, "trailing_window": trail_window,
                         "mandi_history_closed_through": history.ym_label(closed_max), **seed_meta, **ctx_meta}
            # Persist replay for verification against the same code path.
            sig_hist.to_csv(hist_dir / "replayed_signals.csv", index=False)
            ctx.extras["sig_hist"] = sig_hist
            ctx.extras["nat_h"] = nat_h
            ctx.extras["cpi_h"] = cpi_h
            backtest = run_backtest(
                nat_h, cpi_h, cur_ym, nat_live=nat, cpi_live=cpi, decision_date=ctx.run_id,
            )
        except Exception as e:  # noqa: BLE001
            hist_meta = {"ok": False, "error": repr(e), **seed_meta}
            print("! history metrics failed:", e)
            backtest = {"ok": False, "today": {"calls": []}, "error": repr(e)}
    else:
        backtest = {"ok": False, "today": {"calls": []}}
    if "typical_states_12m" not in table:
        table = core.add_coverage(table, None)
    for col, default in (("speed_label", "Unknown"), ("speed_tag", "unknown"), ("trail_link", "insufficient history"),
                         ("trail_window", hist_meta.get("trailing_window")), ("trail_corr_k0", pd.NA),
                         ("trail_corr_k1", pd.NA), ("trail_hit_k0", pd.NA), ("trail_hit_n_k0", pd.NA),
                         ("trail_n_k0", pd.NA), ("speed_n", 0)):
        if col not in table.columns:
            table[col] = default
    table = table.sort_values("pressure_score", ascending=False, na_position="last").reset_index(drop=True)

    out = ctx.output_dir
    def _write(frame, path, rounded=None):
        data = frame if frame is not None else pd.DataFrame()
        if rounded is not None and len(data):
            data = data.round(rounded)
        if data.empty and len(data.columns) == 0:
            path.write_text("")
            return
        data.to_csv(path, index=False)

    _write(table, out / "pressure_scores.csv", 6)
    _write(nat, out / "mandi_national.csv", 3)
    _write(states, out / "mandi_states.csv")
    if cpi is None or (cpi.empty and len(cpi.columns) == 0):
        cpi = pd.DataFrame(columns=["label", "cpi_item", "cpi_code", "year", "month", "sector", "index", "inflation"])
    _write(cpi, out / "cpi_items.csv")
    _write(ll, out / "lead_lag.csv", 3)
    _write(rain_anom, out / "rainfall_anomaly.csv", 2)
    if ctx_df is None or ctx_df.empty:
        ctx_df = pd.DataFrame(columns=["group", "n_signals", "n_k0", "pct_cpi_up_k0", "median_cpi_mom_k0", "n_k1", "pct_cpi_up_k1", "median_cpi_mom_k1"])
    ctx_df.round(2).to_csv(out / "signal_context.csv", index=False)
    weights.to_csv(out / "cpi_weights.csv", index=False)
    write_backtest(backtest, out / "signals_and_backtest.json")
    calls = ((backtest.get("today") or {}).get("calls") or [])
    if calls:
        pd.DataFrame(calls).to_csv(out / "forward_calls.csv", index=False)
    counts = _counts(table)
    if table.pressure_score.notna().any():
        make_chart(table, out, counts, mandi_ym, cpi_ym, partial)

    observations = []
    fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for r in table.itertuples():
        for metric, unit in (("pressure_score", "score"), ("mandi_mom_pct", "pct"), ("mandi_yoy_pct", "pct"),
                             ("cpi_yoy_pct", "pct"), ("cpi_weight_pct", "pct")):
            val = getattr(r, metric, None)
            observations.append({
                "product": ctx.product, "obs_date": ctx.run_id, "source": "analysis",
                "entity": r.commodity, "metric": metric,
                "value": None if val is None or pd.isna(val) else float(val),
                "value_text": None if val is None or pd.isna(val) else str(val),
                "unit": unit, "fetched_at": fetched_at,
            })
        observations.append({
            "product": ctx.product, "obs_date": ctx.run_id, "source": "analysis",
            "entity": r.commodity, "metric": "signal", "value": None,
            "value_text": r.signal, "unit": None, "fetched_at": fetched_at,
        })

    summary = {
        "run_date": ctx.run_id,
        "mandi_latest_month": f"{mandi_ym[0]}-{mandi_ym[1]:02d}",
        "mandi_latest_is_month_to_date": partial,
        "cpi_latest_month": f"{cpi_ym[0]}-{cpi_ym[1]:02d}" if cpi_ym else None,
        "cpi_headline": headline.to_dict("records") if headline is not None and len(headline) else [],
        "monsoon": monsoon,
        "rainfall_collection": fetched.get("rain_coll"),
        "sources": fetched.get("status"),
        "signal_counts": counts,
        "easing_but_rising": table.loc[table.easing_but_rising, "commodity"].tolist(),
        "history": hist_meta,
        "signals": table[["commodity", "signal", "pressure_score"]].round(2).to_dict("records"),
        "backtest": backtest,
        "forward_calls": (backtest.get("today") or {}).get("calls") or [],
        "call_groups": (backtest.get("today") or {}).get("groups") or {},
    }
    return {
        "table": table,
        "backtest": backtest,
        "nat": nat,
        "states": states,
        "cpi": cpi,
        "weights": weights,
        "lead_lag": ll,
        "rain_anom": rain_anom,
        "signal_context": ctx_df,
        "counts": counts,
        "mandi_ym": mandi_ym,
        "cpi_ym": cpi_ym,
        "partial": partial,
        "summary": summary,
        "observations": observations,
        "commodities": commodities,
        "history_dir": hist_dir,
    }


def validate(ctx, analysis) -> list[CheckResult]:
    table = analysis["table"]
    results = [
        require_columns(table, ["commodity", "signal", "pressure_score", "mandi_mom_pct", "cpi_weight_pct"], "pressure_schema"),
        require_min_rows(table, 1, "pressure_rows"),
    ]
    nan_ok = True
    if len(table):
        insuf = table[table.signal == "INSUFFICIENT DATA"]
        nan_ok = bool(insuf.pressure_score.isna().all()) if len(insuf) else True
        nan_ok = nan_ok and bool(table[table.pressure_score.isna()].signal.eq("INSUFFICIENT DATA").all()) if table.pressure_score.isna().any() else nan_ok
    results.append(CheckResult("unscorable rows have NaN score (nothing imputed)", nan_ok))
    results.append(CheckResult(
        "signal vocabulary",
        set(table.signal) <= {"WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"},
    ))
    return results
