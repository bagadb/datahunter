"""Turn raw source tables into early-warning signals. Deterministic; never LLM."""
import numpy as np
import pandas as pd

from products.food_intelligence.fmt import sgn


def pct(a, b):
    if a is None or b is None or pd.isna(a) or pd.isna(b) or b == 0:
        return np.nan
    return (a / b - 1.0) * 100.0


def national_mandi(nat_df, states):
    """National mandi series with % changes computed on a MATCHED set of states."""
    df = nat_df.copy()
    mom, yoy, n_mom, n_yoy = [], [], [], []
    for r in df.itertuples():
        s = states[(states.label == r.label) & (states.year == r.year) & (states.month == r.month)] if not states.empty else states
        a = s.dropna(subset=["price", "price_prev_month"]) if len(s) else s
        b = s.dropna(subset=["price", "price_prev_year"]) if len(s) else s
        mom.append(pct(a.price.mean(), a.price_prev_month.mean()) if len(a) else np.nan)
        yoy.append(pct(b.price.mean(), b.price_prev_year.mean()) if len(b) else np.nan)
        n_mom.append(len(a)); n_yoy.append(len(b))
    df["mandi_mom_pct"], df["mandi_yoy_pct"] = mom, yoy
    df["n_states_mom"], df["n_states_yoy"] = n_mom, n_yoy
    df["ym"] = df.year * 100 + df.month
    return df.sort_values(["label", "ym"])


def lead_lag(nat, cpi):
    if nat.empty or cpi.empty:
        return pd.DataFrame()
    c = cpi[cpi.sector == "Combined"].copy()
    c["ym"] = c.year * 100 + c.month
    out = []
    for label, g in nat.groupby("label"):
        m = g.set_index("ym")["mandi_yoy_pct"].dropna()
        cc = c[c.label == label].set_index("ym")["inflation"].dropna()
        if m.empty or cc.empty:
            continue
        idx = sorted(cc.index)
        nxt = {a: cc[b] for a, b in zip(idx[:-1], idx[1:])}
        same = pd.concat([m, cc], axis=1, join="inner").dropna()
        lead = pd.concat([m, pd.Series(nxt)], axis=1, join="inner").dropna()
        out.append({
            "label": label,
            "n_same_month": len(same),
            "corr_same_month": same.corr().iloc[0, 1] if len(same) >= 3 else np.nan,
            "n_lead_1m": len(lead),
            "corr_mandi_leads_cpi_1m": lead.corr().iloc[0, 1] if len(lead) >= 3 else np.nan,
        })
    return pd.DataFrame(out)


def top_states(states, y, m, k=3):
    if states.empty:
        return {}
    s = states[(states.year == y) & (states.month == m)].dropna(subset=["price", "mom_pct"])
    res = {}
    for label, g in s.groupby("label"):
        g = g.sort_values("mom_pct", ascending=False).head(k)
        res[label] = "; ".join(f"{r.state} {sgn(r.mom_pct)}%" for r in g.itertuples())
    return res


def classify(mom, acc, weight):
    if pd.isna(mom) or pd.isna(acc) or pd.isna(weight):
        return np.nan, "INSUFFICIENT DATA", "INSUFFICIENT DATA", False, False, ""
    score = weight * (0.5 * mom + 0.5 * acc)
    if mom >= 5 and acc > 0:
        sig = "WARNING"
    elif score > 0:
        sig = "WATCH"
    else:
        sig = "EASING"
    ebr = sig == "EASING" and mom > 0
    wbf = sig == "WATCH" and mom < 0
    detail, note = sig, ""
    if ebr:
        detail = "EASING (base effect)"
        note = f"EASING on base effect: YoY cooling (accel {sgn(acc)}pp) outweighs a fresh price rise; mandi still up {sgn(mom)}% MoM"
    elif wbf:
        detail = "WATCH (YoY-driven)"
        flat = round(mom, 1) == 0
        note = (f"WATCH is YoY-driven (YoY acceleration {sgn(acc)}pp), not a current-month price rise: "
                + (f"mandi price is flat this month ({sgn(mom)}% MoM)" if flat else f"mandi price fell this month ({sgn(mom)}% MoM)"))
    return score, sig, detail, ebr, wbf, note


def pressure_table(nat, cpi, weights, cpi_ym, mandi_ym, states, commodities, dgi=None, partial=False, typical=None):
    rows = []
    cy, cm = cpi_ym if cpi_ym else (None, None)
    my, mm = mandi_ym
    c = cpi[cpi.sector == "Combined"] if not cpi.empty else cpi
    hot_states = top_states(states, my, mm)
    for label, _, ag_name, cpi_item in commodities:
        g = nat[nat.label == label].set_index("ym") if not nat.empty else pd.DataFrame()
        now = g.loc[my * 100 + mm] if (my * 100 + mm) in g.index else None
        at_cpi = g.loc[cy * 100 + cm] if cy and (cy * 100 + cm) in g.index else None
        cpi_now = c[(c.label == label) & (c.year == cy) & (c.month == cm)] if cy else pd.DataFrame()
        pm_y, pm_m = (cy, cm - 1) if cm and cm > 1 else ((cy - 1, 12) if cy else (None, None))
        cpi_prev = c[(c.label == label) & (c.year == pm_y) & (c.month == pm_m)] if cy else pd.DataFrame()
        w = weights.loc[weights.cpi_item == cpi_item, "cpi_weight_pct"]
        row = {
            "commodity": label,
            "agmarknet_name": ag_name,
            "cpi_item": cpi_item,
            "cpi_weight_pct": float(w.iloc[0]) if len(w) else np.nan,
            "mandi_month": f"{my}-{mm:02d}",
            "mandi_price_rs_qtl": now.price if now is not None else np.nan,
            "mandi_mom_pct": now.mandi_mom_pct if now is not None else np.nan,
            "mandi_yoy_pct": now.mandi_yoy_pct if now is not None else np.nan,
            "cpi_month": f"{cy}-{cm:02d}" if cy else None,
            "mandi_yoy_at_cpi_month_pct": at_cpi.mandi_yoy_pct if at_cpi is not None else np.nan,
            "cpi_yoy_pct": float(cpi_now.inflation.iloc[0]) if len(cpi_now) else np.nan,
            "cpi_yoy_prev_month_pct": float(cpi_prev.inflation.iloc[0]) if len(cpi_prev) else np.nan,
            "n_states_mom": now.n_states_mom if now is not None else 0,
            "n_states_yoy": now.n_states_yoy if now is not None else 0,
            "top_states_mom": hot_states.get(label, ""),
        }
        row["yoy_accel_pp"] = row["mandi_yoy_pct"] - row["mandi_yoy_at_cpi_month_pct"]
        row["cpi_contribution_pp"] = row["cpi_weight_pct"] * row["cpi_yoy_pct"] / 100.0
        row["pressure_score"], row["signal"], row["signal_detail"], row["easing_but_rising"], \
            row["watch_but_falling"], row["signal_note"] = classify(row["mandi_mom_pct"], row["yoy_accel_pp"], row["cpi_weight_pct"])
        row["mandi_is_partial"] = bool(partial)
        row["mandi_basis"] = "month-to-date (partial)" if partial else "closed month"
        rows.append(row)
    df = pd.DataFrame(rows)
    if dgi is not None and not dgi.empty:
        df = df.merge(dgi.rename(columns={"label": "commodity"}), on="commodity", how="left")
    return df.sort_values("pressure_score", ascending=False, na_position="last").reset_index(drop=True)


def add_coverage(table, typical):
    t = table.merge(typical, on="commodity", how="left") if typical is not None and len(typical) else table.assign(typical_states_12m=np.nan)
    t["coverage_pct"] = np.where(t.typical_states_12m > 0, 100.0 * t.n_states_mom / t.typical_states_12m, np.nan)
    t["coverage_flag"] = np.where((t.n_states_mom < 5) | (t.coverage_pct < 60), "thin", "ok")
    return t


def rainfall_context(series):
    if series is None or series.empty:
        return pd.DataFrame(), None
    s = series.copy()
    s.index = pd.PeriodIndex(s.index, freq="M")
    base = s[(s.index.year >= 1991) & (s.index.year <= 2020)]
    clim = base.groupby(base.index.month).mean()
    last = s.iloc[-12:]
    anom = pd.DataFrame({"month": [str(p) for p in last.index], "rain_mm": last.values,
                         "normal_mm": [clim[p.month] for p in last.index]})
    anom["anomaly_pct"] = (anom.rain_mm / anom.normal_mm - 1) * 100
    yrs = sorted({p.year for p in s.index if p.month == 9})
    monsoon = None
    if yrs:
        y = yrs[-1]
        tot = s[(s.index.year == y) & (s.index.month.isin([6, 7, 8, 9]))].sum()
        norm = clim[[6, 7, 8, 9]].sum()
        monsoon = {"year": y, "jjas_mm": round(float(tot), 1), "normal_mm": round(float(norm), 1),
                   "anomaly_pct": round(float((tot / norm - 1) * 100), 1)}
    return anom, monsoon
