"""Forward-looking Food Intelligence calls and walk-forward backtest.

Python computes every call, hit rate, and example. No look-ahead: a decision in
month t uses wholesale prices through t and retail CPI through t-1.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

DEADBAND = 0.5  # two-month wholesale momentum inside +/-0.5% counts as flat
DUP_ITEMS = {"Wheat atta"}
CALL_LABEL = {
    "UP": "Likely pricier next",
    "DOWN": "Likely to cool off next",
    "MIXED": "Mixed",
}


def shift(ym, k):
    y, m = divmod(int(ym), 100)
    t = y * 12 + (m - 1) + k
    return (t // 12) * 100 + t % 12 + 1


def label_ym(ym):
    names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    y, m = divmod(int(ym), 100)
    return f"{names[m - 1]} {y}"


def pct(x, d=1):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    try:
        if pd.isna(x):
            return None
    except TypeError:
        pass
    return round(float(x), d)


def pct_txt(x, d=1) -> str:
    value = pct(x, d)
    return "n/a" if value is None else str(value)


def call_of(m2, r):
    out = []
    for a, b in zip(m2, r):
        if pd.isna(a) or pd.isna(b) or abs(a) < DEADBAND or b == 0 or np.sign(a) != np.sign(b):
            out.append("MIXED")
        else:
            out.append("UP" if a > 0 else "DOWN")
    return out


def _nat_frame(nat_h: pd.DataFrame, nat_live: pd.DataFrame | None) -> pd.DataFrame:
    frames = []
    if nat_h is not None and len(nat_h):
        h = nat_h.copy()
        if "ym" not in h.columns:
            h["ym"] = h.year * 100 + h.month
        frames.append(h)
    if nat_live is not None and len(nat_live):
        live = nat_live.copy()
        if "ym" not in live.columns:
            live["ym"] = live.year * 100 + live.month
        frames.append(live)
    if not frames:
        return pd.DataFrame(columns=["label", "ym", "mandi_mom_pct", "mandi_yoy_pct"])
    nat = pd.concat(frames, ignore_index=True)
    nat = nat.dropna(subset=["label", "ym"])
    nat["ym"] = nat["ym"].astype(int)
    # Live / later rows win for the same commodity-month.
    nat = nat.sort_values(["label", "ym"]).drop_duplicates(["label", "ym"], keep="last")
    return nat


def _cpi_frame(cpi_h: pd.DataFrame, cpi_live: pd.DataFrame | None) -> pd.DataFrame:
    frames = []
    if cpi_h is not None and len(cpi_h):
        frames.append(cpi_h.copy())
    if cpi_live is not None and len(cpi_live):
        live = cpi_live.copy()
        if "sector" in live.columns:
            live = live[live.sector == "Combined"]
        if "ym" not in live.columns and {"year", "month"} <= set(live.columns):
            live["ym"] = live.year * 100 + live.month
        if "commodity" not in live.columns and "label" in live.columns:
            live["commodity"] = live["label"]
        if "cpi_yoy" not in live.columns and "inflation" in live.columns:
            live["cpi_yoy"] = live["inflation"]
        if "cpi_mom" not in live.columns and "index" in live.columns:
            live = live.sort_values(["commodity", "ym"])
            live["cpi_mom"] = live.groupby("commodity")["index"].pct_change() * 100
        frames.append(live)
    if not frames:
        return pd.DataFrame(columns=["commodity", "ym", "cpi_mom", "cpi_yoy"])
    cpi = pd.concat(frames, ignore_index=True)
    cpi = cpi.dropna(subset=["commodity", "ym"])
    cpi["ym"] = cpi["ym"].astype(int)
    keep = [c for c in ["commodity", "ym", "cpi_mom", "cpi_yoy", "idx24"] if c in cpi.columns]
    cpi = cpi[keep].sort_values(["commodity", "ym"]).drop_duplicates(["commodity", "ym"], keep="last")
    return cpi


def build_panel(nat_h, cpi_h, today_t: int, nat_live=None, cpi_live=None) -> pd.DataFrame:
    n = _nat_frame(nat_h, nat_live)
    c = _cpi_frame(cpi_h, cpi_live)
    rows = []
    labels = sorted(set(n["label"].dropna().unique()) | set(c["commodity"].dropna().unique()))
    for lab in labels:
        if lab in DUP_ITEMS:
            continue
        g = n[n.label == lab].set_index("ym") if len(n) else pd.DataFrame()
        cc = c[c.commodity == lab].set_index("ym") if len(c) else pd.DataFrame()
        months = sorted(set(g.index.tolist() if len(g) else []) | {int(today_t)})
        for t in months:
            t = int(t)
            tm1 = shift(t, -1)
            tp1 = shift(t, 1)
            r = {"label": lab, "t": t}
            r["m_mom"] = g.loc[t, "mandi_mom_pct"] if len(g) and t in g.index and "mandi_mom_pct" in g.columns else np.nan
            r["m_yoy"] = g.loc[t, "mandi_yoy_pct"] if len(g) and t in g.index and "mandi_yoy_pct" in g.columns else np.nan
            r["m_mom_prev"] = g.loc[tm1, "mandi_mom_pct"] if len(g) and tm1 in g.index and "mandi_mom_pct" in g.columns else np.nan
            r["c_mom_prev"] = cc.loc[tm1, "cpi_mom"] if len(cc) and tm1 in cc.index and "cpi_mom" in cc.columns else np.nan
            r["c_yoy_prev"] = cc.loc[tm1, "cpi_yoy"] if len(cc) and tm1 in cc.index and "cpi_yoy" in cc.columns else np.nan
            r["out1"] = cc.loc[t, "cpi_mom"] if len(cc) and t in cc.index and "cpi_mom" in cc.columns else np.nan
            if (
                len(cc)
                and t in cc.index
                and tp1 in cc.index
                and pd.notna(cc.loc[t, "cpi_mom"])
                and pd.notna(cc.loc[tp1, "cpi_mom"])
            ):
                r["out2"] = ((1 + cc.loc[t, "cpi_mom"] / 100) * (1 + cc.loc[tp1, "cpi_mom"] / 100) - 1) * 100
            else:
                r["out2"] = np.nan
            rows.append(r)
    panel = pd.DataFrame(rows)
    if panel.empty:
        return panel
    panel["m_mom2"] = panel["m_mom"] + panel["m_mom_prev"]
    panel["gap_pp"] = panel["m_yoy"] - panel["c_yoy_prev"]
    panel["call"] = call_of(panel["m_mom2"], panel["c_mom_prev"])
    return panel


def evaluate(d, call_sign, out):
    d = d[d[out].notna() & (d[out] != 0) & (call_sign.loc[d.index] != 0)]
    if d.empty:
        return dict(calls=0, correct=0, hit_rate_pct=None, pricier_calls=0, pricier_correct=0,
                    pricier_hit_rate_pct=None, cheaper_calls=0, cheaper_correct=0, cheaper_hit_rate_pct=None,
                    baseline_always_pricier_pct=None)
    cs = call_sign.loc[d.index]
    ok = cs == np.sign(d[out])
    up = cs > 0
    return dict(
        calls=int(len(d)),
        correct=int(ok.sum()),
        hit_rate_pct=pct(ok.mean() * 100) if len(d) else None,
        pricier_calls=int(up.sum()),
        pricier_correct=int(ok[up].sum()),
        pricier_hit_rate_pct=pct(ok[up].mean() * 100) if up.any() else None,
        cheaper_calls=int((~up).sum()),
        cheaper_correct=int(ok[~up].sum()),
        cheaper_hit_rate_pct=pct(ok[~up].mean() * 100) if (~up).any() else None,
        baseline_always_pricier_pct=pct((d[out] > 0).mean() * 100) if len(d) else None,
    )


def _exrow(r):
    return dict(
        commodity=r.label,
        decision_month=label_ym(r.t),
        call=CALL_LABEL.get(r.call, r.call),
        wholesale_2m_momentum_pct=pct(r.m_mom2),
        last_retail_monthly_change_pct=pct(r.c_mom_prev, 2),
        next_retail_release_month=label_ym(r.t),
        next_retail_monthly_change_pct=pct(r.out1, 2),
        two_month_retail_change_pct=pct(r.out2, 2),
        correct=bool(r.correct),
        verdict="Right" if r.correct else "Wrong",
    )


def run_backtest(nat_h, cpi_h, today_t: int, nat_live=None, cpi_live=None, decision_date: str | None = None) -> dict:
    panel = build_panel(nat_h, cpi_h, today_t, nat_live=nat_live, cpi_live=cpi_live)
    empty = {
        "ok": False,
        "rule": {},
        "backtest_span": {},
        "overall": {},
        "coverage": {},
        "today": {"calls": []},
        "examples": [],
        "biggest_misses": [],
        "per_commodity": [],
    }
    if panel.empty:
        return empty

    hist = panel[panel.t < int(today_t)].copy()
    hist = hist[hist.out1.notna()]
    sgn = {"UP": 1, "DOWN": -1, "MIXED": 0}
    hist["call_sign"] = hist.call.map(sgn)
    called = hist[hist.call != "MIXED"]

    res = {
        "ok": True,
        "rule": {
            "name": "Agreement rule",
            "plain": (
                "Look at how wholesale prices moved over the last two months, and how shop prices moved last month. "
                "If both point up, the call is likely pricier next. If both point down, the call is likely to cool off next. "
                "If they disagree, or wholesale barely moved, the call is mixed."
            ),
            "definition": (
                "M = mandi MoM(t) + mandi MoM(t-1). R = CPI MoM(t-1). "
                "UP if M >= +0.5% and R>0; DOWN if M <= -0.5% and R<0; otherwise MIXED."
            ),
            "no_look_ahead": (
                "Each call uses only mandi data up to t and CPI data up to t-1. "
                "Hit rates are indicative: the CPI history uses the published series, and the rule was chosen after comparing a handful of simple rules on this same history."
            ),
        },
    }
    if hist.empty:
        res.update(empty)
        res["ok"] = False
        return res

    res["backtest_span"] = dict(
        first_decision_month=label_ym(hist.t.min()),
        last_decision_month=label_ym(hist.t.max()),
        commodities=int(hist.label.nunique()),
        commodity_months=int(len(hist)),
    )
    res["overall"] = {}
    for key, out in [("next_release", "out1"), ("two_months", "out2")]:
        o = evaluate(called, called.call_sign, out)
        d = called[called[out].notna() & (called[out] != 0)]
        if len(d):
            pers = np.sign(d.c_mom_prev)
            mandi = np.sign(d.m_mom2)
            o["baseline_repeat_last_retail_move_pct"] = pct((pers == np.sign(d[out])).mean() * 100)
            o["baseline_wholesale_momentum_only_pct"] = pct((mandi == np.sign(d[out])).mean() * 100)
        res["overall"][key] = o

    evaluated = hist[hist.out1 != 0]
    directional = called[called.out1 != 0]
    res["coverage"] = dict(
        commodity_months_evaluated=int(len(evaluated)),
        directional_calls=int(len(directional)),
        mixed_no_call=int(len(hist[(hist.call == "MIXED") & (hist.out1 != 0)])),
    )
    if res["coverage"]["commodity_months_evaluated"]:
        res["coverage"]["directional_call_share_pct"] = pct(
            100 * res["coverage"]["directional_calls"] / res["coverage"]["commodity_months_evaluated"]
        )

    hm = hist[(hist.out1.notna()) & (hist.out1 != 0)]
    mix = hm[(hm.call == "MIXED")].dropna(subset=["c_mom_prev", "m_mom2"])
    allp = hm.dropna(subset=["c_mom_prev"])
    allp = allp[allp.c_mom_prev != 0]
    res["mixed_months_check"] = dict(
        mixed_months_next_release=int(len(mix)),
        repeat_last_retail_move_hit_pct_in_mixed=pct((np.sign(mix.c_mom_prev) == np.sign(mix.out1)).mean() * 100) if len(mix) else None,
        wholesale_momentum_hit_pct_in_mixed=pct((np.sign(mix.m_mom2) == np.sign(mix.out1)).mean() * 100) if len(mix) else None,
        always_pricier_pct_in_mixed=pct((mix.out1 > 0).mean() * 100) if len(mix) else None,
        repeat_last_retail_move_hit_pct_all_months=pct((np.sign(allp.c_mom_prev) == np.sign(allp.out1)).mean() * 100) if len(allp) else None,
        always_pricier_pct_all_months=pct((hm.out1 > 0).mean() * 100) if len(hm) else None,
        note=(
            "On months where the rule makes a call, it points the same way as simply repeating last month's shop-price move. "
            "Its value is knowing when that recent trend can be trusted: in mixed months, repeating last month's shop move is closer to a coin flip."
        ),
    )

    by_year = []
    for y, g in called.groupby(called.t // 100):
        e1 = evaluate(g, g.call_sign, "out1")
        e2 = evaluate(g, g.call_sign, "out2")
        by_year.append(dict(
            year=int(y),
            next_release_calls=e1["calls"],
            next_release_hit_rate_pct=e1["hit_rate_pct"],
            two_month_calls=e2["calls"],
            two_month_hit_rate_pct=e2["hit_rate_pct"],
            always_pricier_pct=e1["baseline_always_pricier_pct"],
        ))
    res["by_year"] = by_year

    per = []
    for lab, g in hist.groupby("label"):
        gc = g[g.call != "MIXED"]
        e1 = evaluate(gc, gc.call_sign, "out1")
        e2 = evaluate(gc, gc.call_sign, "out2")
        per.append(dict(
            commodity=lab,
            next_release_calls=e1["calls"],
            next_release_correct=e1["correct"],
            next_release_hit_rate_pct=e1["hit_rate_pct"],
            two_month_calls=e2["calls"],
            two_month_hit_rate_pct=e2["hit_rate_pct"],
            pricier_calls=e1["pricier_calls"],
            pricier_hit_rate_pct=e1["pricier_hit_rate_pct"],
            cheaper_calls=e1["cheaper_calls"],
            cheaper_hit_rate_pct=e1["cheaper_hit_rate_pct"],
            always_pricier_pct=e1["baseline_always_pricier_pct"],
        ))
    res["per_commodity"] = sorted(per, key=lambda x: -(x["next_release_hit_rate_pct"] or 0))

    ex = called[called.out1.notna() & (called.out1 != 0)].copy()
    examples = []
    misses = []
    if len(ex):
        ex["correct"] = ex.call_sign == np.sign(ex.out1)

        def pick(cond, biggest=True):
            d = ex[cond]
            if not len(d):
                return None
            d = d.assign(mag=d.out1.abs()).sort_values(["mag", "t"], ascending=[not biggest, False])
            return d.iloc[0]

        for cond in [
            ex.correct & (ex.call == "UP"),
            ex.correct & (ex.call == "DOWN"),
            ~ex.correct,
        ]:
            r = pick(cond)
            if r is not None:
                row = _exrow(r)
                if row not in examples:
                    examples.append(row)
        miss_df = ex[~ex.correct].sort_values("out1", key=lambda s: s.abs(), ascending=False).head(5)
        misses = [_exrow(r) for _, r in miss_df.iterrows()]
        hit_df = ex[ex.correct].sort_values("t", ascending=False).head(5)
        hits = [_exrow(r) for _, r in hit_df.iterrows()]
    else:
        hits = []
    res["examples"] = examples
    res["biggest_misses"] = misses
    res["recent_hits"] = hits
    # Combined hits-and-misses table for the report.
    table_rows = []
    seen = set()
    for row in examples + misses + hits:
        key = (row["commodity"], row["decision_month"], row["call"])
        if key in seen:
            continue
        seen.add(key)
        table_rows.append(row)
    res["hits_and_misses"] = table_rows[:10]

    today = panel[panel.t == int(today_t)].copy()
    permap = {p["commodity"]: p for p in per}
    calls = []
    for _, r in today.iterrows():
        pc = permap.get(r.label, {})
        dirn = r.call
        same = None
        if dirn == "UP":
            same = dict(calls=pc.get("pricier_calls"), hit_rate_pct=pc.get("pricier_hit_rate_pct"))
        if dirn == "DOWN":
            same = dict(calls=pc.get("cheaper_calls"), hit_rate_pct=pc.get("cheaper_hit_rate_pct"))
        leading = (
            f"Wholesale two-month move {pct_txt(r.m_mom2, 2)}%; last shop-price monthly change {pct_txt(r.c_mom_prev, 2)}%"
        )
        calls.append(dict(
            commodity=r.label,
            call=CALL_LABEL.get(dirn, dirn),
            call_code=dirn,
            leading_signal=leading,
            wholesale_mom_pct=pct(r.m_mom),
            wholesale_mom_prev_pct=pct(r.m_mom_prev),
            wholesale_2m_momentum_pct=pct(r.m_mom2, 2),
            wholesale_yoy_pct=pct(r.m_yoy),
            retail_mom_prev_pct=pct(r.c_mom_prev, 2),
            retail_yoy_prev_pct=pct(r.c_yoy_prev, 2),
            wholesale_minus_retail_yoy_gap_pp=pct(r.gap_pp),
            commodity_hit_rate_next_release_pct=pc.get("next_release_hit_rate_pct"),
            commodity_calls_tested=pc.get("next_release_calls"),
            same_direction_hit_rate_pct=same["hit_rate_pct"] if same else None,
            same_direction_calls_tested=same["calls"] if same else None,
            commodity_two_month_hit_rate_pct=pc.get("two_month_hit_rate_pct"),
        ))
    order = {"Likely pricier next": 0, "Likely to cool off next": 1, "Mixed": 2}
    calls.sort(key=lambda x: (order.get(x["call"], 9), -abs(x["wholesale_2m_momentum_pct"] or 0)))
    mandi_month = label_ym(today_t)
    cpi_month = label_ym(shift(today_t, -1))
    res["today"] = dict(
        decision_date=decision_date,
        wholesale_month=mandi_month,
        latest_retail_cpi_month=cpi_month,
        predicts=f"Shop-price direction for {mandi_month} (next official retail release) and over the following two months",
        calls=calls,
        groups={
            "Likely pricier next": [c["commodity"] for c in calls if c["call"] == "Likely pricier next"],
            "Likely to cool off next": [c["commodity"] for c in calls if c["call"] == "Likely to cool off next"],
            "Mixed": [c["commodity"] for c in calls if c["call"] == "Mixed"],
        },
    )
    res["data_notes"] = {
        "history_wholesale": "Agmarknet national matched-state wholesale prices from the real historical baseline, with live closed months overlaid when available.",
        "history_retail": "MoSPI CPI item indices from the real historical baseline, with live published months overlaid when available.",
        "deadband": "Wholesale momentum within +/-0.5% over two months counts as flat, so the call is mixed.",
    }
    return res


def write_backtest(result: dict, path: Path) -> None:
    path = Path(path)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n")
