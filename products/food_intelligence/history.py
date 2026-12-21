"""Stored real history + strictly-trailing validation metrics. No look-ahead."""
from pathlib import Path

import numpy as np
import pandas as pd

from products.food_intelligence import analysis_core as analysis

DUP_ITEMS = {"Wheat atta"}
WINDOW = 36
MIN_PAIRS = 24
SPEED_MIN_PAIRS = 36
SPEED_FLOOR = 0.35
SPEED_GAP = 0.15

SPEED_LABEL = {"fast": "Fast (same month)", "slow": "Slow (next month)", "mixed": "Mixed (same + next)",
               "weak": "Weak link", "unknown": "Unknown"}


def prev(v, k=1):
    y, m = divmod(int(v), 100)
    t = y * 12 + (m - 1) - k
    return (t // 12) * 100 + t % 12 + 1


def ym_label(v):
    return f"{int(v) // 100}-{int(v) % 100:02d}"


def history_dir(workdir: Path) -> Path:
    return Path(workdir) / "data" / "food_intelligence" / "history"


def load_store(hist: Path):
    nat_path = hist / "mandi_history_national.csv"
    cpi_path = hist / "cpi_panel_spliced.csv"
    if not nat_path.exists() or not cpi_path.exists():
        return pd.DataFrame(), pd.DataFrame()
    return pd.read_csv(nat_path), pd.read_csv(cpi_path)


def seed_store_from_fixtures(hist: Path, fixtures: Path | None):
    hist.mkdir(parents=True, exist_ok=True)
    if fixtures is None:
        return
    for name in ("mandi_history_national.csv", "cpi_panel_spliced.csv"):
        src = Path(fixtures) / "history" / name
        dst = hist / name
        if src.exists() and not dst.exists():
            dst.write_bytes(src.read_bytes())
    for extra in ("replayed_signals.csv", "trailing_oos_panel.csv"):
        src = Path(fixtures) / "history" / extra
        dst = hist / extra
        if src.exists() and not dst.exists():
            dst.write_bytes(src.read_bytes())


def update_store(hist: Path, nat_h, cpi_h, nat_live, cpi_live, cur_ym):
    if nat_h is None or nat_h.empty:
        nat_h = pd.DataFrame(columns=["label", "year", "month", "price", "price_prev_month", "price_prev_year",
                                      "mandi_mom_pct", "mandi_yoy_pct", "n_states_mom", "n_states_yoy", "ym"])
    if cpi_h is None or cpi_h.empty:
        cpi_h = pd.DataFrame(columns=["ym", "commodity", "idx24", "off_yoy24", "mom24", "yoy24", "cpi_mom", "cpi_yoy"])
    if nat_live is not None and len(nat_live):
        keep = ["label", "year", "month", "price", "price_prev_month", "price_prev_year", "mandi_mom_pct",
                "mandi_yoy_pct", "n_states_mom", "n_states_yoy", "ym"]
        new = nat_live[nat_live.ym < cur_ym][keep].dropna(subset=["price"])
        old = nat_h[nat_h.ym < cur_ym] if "ym" in nat_h.columns and len(nat_h) else nat_h
        if len(old) and len(new):
            key = set(zip(new.label, new.ym))
            old = old[[(a, b) not in key for a, b in zip(old.label, old.ym)]]
        nat_h = pd.concat([old, new], ignore_index=True).sort_values(["label", "ym"]).reset_index(drop=True)
    else:
        nat_h = nat_h[nat_h.ym < cur_ym] if "ym" in nat_h.columns and len(nat_h) else nat_h
    if cpi_live is not None and len(cpi_live):
        c = cpi_live[cpi_live.sector == "Combined"].copy()
        c["ym"] = c.year * 100 + c.month
        add = []
        for label, g in c.groupby("label"):
            idx = g.set_index("ym")["index"].dropna()
            have = cpi_h[cpi_h.commodity == label].set_index("ym") if len(cpi_h) else pd.DataFrame()
            infl = g.set_index("ym")["inflation"]
            for v in sorted(idx.index):
                if len(have) and v in have.index and pd.notna(have.cpi_mom.get(v) if "cpi_mom" in have.columns else np.nan):
                    continue
                pv = prev(v)
                p_idx = idx.get(pv, have.idx24.get(pv, np.nan) if len(have) and "idx24" in have.columns else np.nan)
                mom = (idx[v] / p_idx - 1) * 100 if pd.notna(p_idx) and p_idx else np.nan
                yoy = infl.get(v, np.nan)
                add.append({"ym": v, "commodity": label, "idx24": idx[v], "off_yoy24": yoy, "mom24": mom,
                            "yoy24": yoy, "cpi_mom": mom, "cpi_yoy": yoy})
        if add:
            a = pd.DataFrame(add)
            if len(cpi_h):
                key = set(zip(a.commodity, a.ym))
                cpi_h = cpi_h[[(x, y) not in key for x, y in zip(cpi_h.commodity, cpi_h.ym)]]
            cpi_h = pd.concat([cpi_h, a], ignore_index=True).sort_values(["commodity", "ym"]).reset_index(drop=True)
    hist.mkdir(parents=True, exist_ok=True)
    nat_h.to_csv(hist / "mandi_history_national.csv", index=False)
    cpi_h.to_csv(hist / "cpi_panel_spliced.csv", index=False)
    return nat_h, cpi_h


def replay_signals(nat_h, weights, upto, commodities):
    nat = nat_h.copy()
    nat["ym"] = nat.year * 100 + nat.month
    empty_cpi = pd.DataFrame(columns=["label", "year", "month", "sector", "inflation"])
    out = []
    for t in sorted(nat.ym.unique()):
        if t > upto or t < 201902:
            continue
        tp = prev(t)
        sl = nat[nat.ym.isin([t, tp])]
        tab = analysis.pressure_table(sl, empty_cpi, weights, (tp // 100, tp % 100), (t // 100, t % 100),
                                      pd.DataFrame(), commodities, None)
        tab["t"] = t
        out.append(tab[["t", "commodity", "signal", "pressure_score", "mandi_mom_pct", "mandi_yoy_pct",
                        "yoy_accel_pp", "easing_but_rising", "watch_but_falling"]])
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def _cpi_series(cpi_h, as_of):
    c = cpi_h[(cpi_h.ym <= as_of) & cpi_h.cpi_mom.notna()]
    return {k: g.set_index("ym")["cpi_mom"] for k, g in c.groupby("commodity")}


def _mandi_series(nat_h, as_of):
    n = nat_h.assign(ym=nat_h.year * 100 + nat_h.month)
    n = n[(n.ym <= as_of) & n.mandi_mom_pct.notna()]
    return {k: g.set_index("ym")["mandi_mom_pct"] for k, g in n.groupby("label")}


def _corr(x, y):
    d = pd.concat([x, y], axis=1, join="inner").dropna()
    if len(d) < 3 or d.iloc[:, 0].std() == 0 or d.iloc[:, 1].std() == 0:
        return np.nan, len(d)
    return float(d.corr().iloc[0, 1]), len(d)


def trailing_metrics(sig, nat_h, cpi_h, as_of, commodities, window=WINDOW, min_pairs=MIN_PAIRS):
    lo = prev(as_of, window)
    M, C = _mandi_series(nat_h, as_of), _cpi_series(cpi_h, as_of)
    s = sig[sig.t <= as_of] if len(sig) else sig
    rows = []
    for label in [c[0] for c in commodities]:
        r = {"commodity": label, "trail_window": f"{ym_label(prev(as_of, window - 1))}..{ym_label(as_of)}"}
        if label in DUP_ITEMS or label not in M or label not in C:
            rows.append(r); continue
        m, c = M[label], C[label]
        m0, c0 = m[(m.index > lo)], c[(c.index > lo)]
        r["trail_corr_k0"], r["trail_n_k0"] = _corr(m0, c0)
        c1 = c.copy(); c1.index = [prev(i, 1) for i in c1.index]
        c1 = c1[(c1.index > prev(lo, 1))]
        r["trail_corr_k1"], r["trail_n_k1"] = _corr(m[(m.index > prev(lo, 1)) & (m.index <= prev(as_of, 1))], c1)
        sg = s[(s.commodity == label) & s.signal.isin(["WARNING", "WATCH", "EASING"])].set_index("t")
        for k in (0, 1):
            ck = c.copy(); ck.index = [prev(i, k) for i in ck.index]
            d = pd.concat([sg.signal.isin(["WARNING", "WATCH"]).rename("up"), (ck > 0).rename("cup"), ck.rename("v")],
                          axis=1, join="inner").dropna()
            d = d[(d.v != 0) & (d.index > prev(lo, k))]
            r[f"trail_hit_k{k}"] = float((d.up == d.cup).mean()) if len(d) else np.nan
            r[f"trail_hit_n_k{k}"] = len(d)
        for k in (0, 1):
            if r.get(f"trail_n_k{k}", 0) < min_pairs:
                r[f"trail_corr_k{k}"] = np.nan
            if r.get(f"trail_hit_n_k{k}", 0) < min_pairs:
                r[f"trail_hit_k{k}"] = np.nan
        rows.append(r)
    out = pd.DataFrame(rows)
    k0 = out["trail_corr_k0"] if "trail_corr_k0" in out else pd.Series(np.nan, index=out.index)
    out["trail_link"] = np.where(k0.isna(), "insufficient history", np.where(k0 >= 0.7, "strong", np.where(k0 >= 0.4, "moderate", "weak")))
    return out


def speed_tags(nat_h, cpi_h, as_of, commodities):
    M, C = _mandi_series(nat_h, as_of), _cpi_series(cpi_h, as_of)
    rows = []
    for label in [c[0] for c in commodities]:
        r = {"commodity": label, "speed_tag": "unknown", "speed_r0": np.nan, "speed_r1": np.nan, "speed_n": 0}
        if label in M and label in C and label not in DUP_ITEMS:
            m, c = M[label], C[label]
            r0, n0 = _corr(m, c)
            c1 = c.copy(); c1.index = [prev(i, 1) for i in c1.index]
            r1, n1 = _corr(m[m.index <= prev(as_of, 1)], c1)
            r.update(speed_r0=r0, speed_r1=r1, speed_n=min(n0, n1))
            if min(n0, n1) >= SPEED_MIN_PAIRS and pd.notna(r0) and pd.notna(r1):
                if max(r0, r1) < SPEED_FLOOR:
                    r["speed_tag"] = "weak"
                elif r0 - r1 >= SPEED_GAP:
                    r["speed_tag"] = "fast"
                elif r1 - r0 >= SPEED_GAP:
                    r["speed_tag"] = "slow"
                else:
                    r["speed_tag"] = "mixed"
        r["speed_label"] = SPEED_LABEL[r["speed_tag"]]
        rows.append(r)
    return pd.DataFrame(rows)


def typical_states(nat_h, as_of_mandi_closed, n=12):
    h = nat_h.assign(ym=nat_h.year * 100 + nat_h.month)
    h = h[(h.ym <= as_of_mandi_closed) & (h.ym > prev(as_of_mandi_closed, n))]
    return h.groupby("label").n_states_mom.median().rename("typical_states_12m").reset_index().rename(columns={"label": "commodity"})


def signal_context(sig, cpi_h, as_of):
    c = cpi_h[(cpi_h.ym <= as_of) & cpi_h.cpi_mom.notna()].set_index(["commodity", "ym"]).cpi_mom
    s = sig[(sig.t <= as_of) & ~sig.commodity.isin(DUP_ITEMS) & sig.signal.isin(["WARNING", "WATCH", "EASING"])].copy()
    s["cpi0"] = [c.get((a, b), np.nan) for a, b in zip(s.commodity, s.t)]
    s["cpi1"] = [c.get((a, prev(b, -1)), np.nan) for a, b in zip(s.commodity, s.t)]
    s["grp"] = s.signal
    s.loc[(s.signal == "EASING") & s.easing_but_rising.fillna(False).astype(bool), "grp"] = "EASING (base effect, MoM>0)"
    s.loc[(s.signal == "EASING") & ~s.easing_but_rising.fillna(False).astype(bool), "grp"] = "EASING (MoM<=0)"
    rows = []
    for g, d in s.groupby("grp"):
        d0, d1 = d.dropna(subset=["cpi0"]), d.dropna(subset=["cpi1"])
        d0, d1 = d0[d0.cpi0 != 0], d1[d1.cpi1 != 0]
        rows.append({"group": g, "n_signals": len(d), "n_k0": len(d0), "pct_cpi_up_k0": (d0.cpi0 > 0).mean() * 100 if len(d0) else np.nan,
                     "median_cpi_mom_k0": d0.cpi0.median(), "n_k1": len(d1),
                     "pct_cpi_up_k1": (d1.cpi1 > 0).mean() * 100 if len(d1) else np.nan, "median_cpi_mom_k1": d1.cpi1.median()})
    n_ease = int((s.signal == "EASING").sum())
    n_base = int(((s.signal == "EASING") & s.easing_but_rising.fillna(False).astype(bool)).sum())
    meta = {"n_easing_signals": n_ease, "n_easing_but_rising": n_base,
            "pct_easing_but_rising": 100 * n_base / n_ease if n_ease else np.nan}
    if len(s):
        meta["first_month"] = ym_label(s.t.min())
        meta["last_month"] = ym_label(s.t.max())
    return pd.DataFrame(rows), meta
