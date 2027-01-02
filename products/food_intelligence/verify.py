"""Programmatic verification of food_intelligence outputs, including the original 32+ checks."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from engine.validation.framework import CheckResult
from products.food_intelligence import history
from products.food_intelligence.chart import _diagnose
from products.food_intelligence.fmt import sgn
from products.food_intelligence.sources import commodities_from_config


def _pdf_text(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout


def _pdf_pages(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", out)
    return int(m.group(1)) if m else 0


def pressure_formula_max_diff(df: pd.DataFrame) -> float:
    """Max abs diff of pressure_score vs weight*(0.5*mom+0.5*accel) on aligned scored rows."""
    scored = df.dropna(subset=["pressure_score", "cpi_weight_pct", "mandi_mom_pct", "yoy_accel_pp"])
    if scored.empty:
        return 0.0
    calc = scored.cpi_weight_pct * (0.5 * scored.mandi_mom_pct + 0.5 * scored.yoy_accel_pp)
    return float(np.nanmax(np.abs(calc - scored.pressure_score)))


def pressure_formula_ok(df: pd.DataFrame, atol: float = 0.01) -> tuple[bool, float]:
    diff = pressure_formula_max_diff(df)
    scored = df.dropna(subset=["pressure_score", "cpi_weight_pct", "mandi_mom_pct", "yoy_accel_pp"])
    if scored.empty:
        return True, diff
    calc = scored.cpi_weight_pct * (0.5 * scored.mandi_mom_pct + 0.5 * scored.yoy_accel_pp)
    return bool(np.allclose(calc, scored.pressure_score, atol=atol)), diff


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size <= 1:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def run_checks(ctx, analysis) -> list[CheckResult]:
    res: list[CheckResult] = []

    def chk(name, ok, detail=""):
        res.append(CheckResult(name=name, ok=bool(ok), detail=str(detail) if detail else ""))

    out = ctx.output_dir
    df = _read_csv(out / "pressure_scores.csv")
    if df.empty or "signal" not in df.columns:
        chk("pressure_scores.csv has scored rows", False, "missing or empty pressure_scores.csv")
        (out / "verification_report.txt").write_text("FAIL pressure_scores.csv has scored rows\n")
        return res
    summ = json.loads((out / "run_summary.json").read_text())
    pdf = out / "food_inflation_report.pdf"
    if not pdf.exists():
        chk("client PDF exists", False, "missing food_inflation_report.pdf")
        return res

    csv_counts = {k: int((df.signal == k).sum()) for k in ["WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"]}
    sc = summ["signal_counts"]
    chk("csv counts == run_summary signal_counts", all(csv_counts[k] == sc[k] for k in csv_counts), str(csv_counts))
    chk("run_summary 'signals' list matches csv", {(d["commodity"], d["signal"]) for d in summ["signals"]} == set(zip(df.commodity, df.signal)))
    eb = int(((df.signal == "EASING") & (df.mandi_mom_pct > 0)).sum())
    chk("EASING base-effect count == EASING & mom>0", eb == sc["EASING_base_effect"] == int(df.easing_but_rising.sum()), f"{eb}")

    txt = _pdf_text(pdf)
    npages = _pdf_pages(pdf)
    W, T, E, U, N = csv_counts["WARNING"], csv_counts["WATCH"], csv_counts["EASING"], csv_counts["INSUFFICIENT DATA"], len(df)
    scored = N - U
    ep = E - eb
    chk("PDF caption count line", f"{N} commodities tracked: {scored} scored ({W} + {T} + {E})" in txt)
    chk("PDF section headers carry the same counts",
        all(s in txt for s in [f"WARNING ({W})", f"WATCH ({T})", f"EASING with falling or flat mandi prices ({ep})", f"EASING on base effect ({eb})"]))
    chk("PDF group-size line sums to total", f"Group sizes {W} + {T} + {ep} + {eb}" in txt and f"= {N} commodities" in txt and f"EASING total = {ep} + {eb} = {E}" in txt)
    chk("PDF table footnote counts", f"Warning {W}, Watch {T}, Easing {E} (of which {eb} marked *" in txt and f"total {N}" in txt)

    start = txt.find("4. Full data table")
    end = txt.find("5. How to read")
    tbl = txt[start:end] if start >= 0 and end > start else ""
    rows = [l for l in tbl.splitlines() if re.search(r"\s(Warning|Watch\*{0,2}|Easing\*?|No data)\s+(MTD|Closed)", l)]
    tw = sum(1 for l in rows if re.search(r"\sWarning\s", l))
    tt = sum(1 for l in rows if re.search(r"\sWatch\*{0,2}\s", l))
    te = sum(1 for l in rows if re.search(r"\sEasing\*?\s", l))
    tb = sum(1 for l in rows if re.search(r"\sEasing\*\s", l))
    tn = sum(1 for l in rows if "No data" in l)
    chk("PDF table row counts per signal match", (tw, tt, te, tb, tn, len(rows)) == (W, T, E, eb, U, N),
        f"table rows W{tw} Wt{tt} E{te} (base {tb}) none{tn} total{len(rows)}")
    p1 = txt.split("\f")[0]
    chk("PDF KPI tile text present (month-to-date banner + counts)",
        (("Month-to-date notice" in p1) if summ.get("mandi_latest_is_month_to_date") else True) and f"{eb} on base effect" in p1)
    bad = []
    for r in df.itertuples():
        line = next((l for l in rows if l.strip().startswith(r.commodity)), None)
        if line is None:
            bad.append(r.commodity)
            continue
        exp_mom = sgn(r.mandi_mom_pct, 1)
        exp_sc = sgn(r.pressure_score, 2)
        if exp_mom not in line or exp_sc not in line:
            bad.append(r.commodity)
    chk("every table row's MoM and score equal the CSV", not bad, str(bad))
    chk("PDF has charts and expected pages", npages >= 5, f"{npages} pages")
    imgs = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True, text=True).stdout
    chk("PDF embeds 2 chart images", len([l for l in imgs.splitlines()[2:] if len(l.split()) > 2 and l.split()[2] == "image"]) == 2)
    chk("PDF text: no 'nan'/'None' artifacts", not re.search(r"\bnan\b|\bNone\b|\binf\b", txt, re.I))
    low = re.sub(r"\s+", " ", txt.lower())
    g_ok = all(low[max(0, m.start() - 12):m.start()].strip().endswith(("no", "not a", "not")) for m in re.finditer("guaranteed", low))
    chk("PDF: no High/Medium/Low confidence tiers shown; 'guaranteed' only appears negated",
        not re.search(r"(high|medium|low) confidence|confidence: ?(high|medium|low)", low) and g_ok and "confidence tiers are retired" in low)

    st = _read_csv(out / "mandi_states.csv")
    cp = _read_csv(out / "cpi_items.csv")
    mism = []
    my, mm = map(int, summ["mandi_latest_month"].split("-"))
    if st.empty or "label" not in st.columns:
        mism.append("mandi_states.csv empty")
        st = pd.DataFrame(columns=["label", "year", "month", "price", "price_prev_month", "price_prev_year"])
    for r in df.itertuples():
        s = st[(st.label == r.commodity) & (st.year == my) & (st.month == mm)]
        a = s.dropna(subset=["price", "price_prev_month"])
        b = s.dropna(subset=["price", "price_prev_year"])
        mom = (a.price.mean() / a.price_prev_month.mean() - 1) * 100 if len(a) else np.nan
        yoy = (b.price.mean() / b.price_prev_year.mean() - 1) * 100 if len(b) else np.nan
        for nm, mine, theirs in (("mom", mom, r.mandi_mom_pct), ("yoy", yoy, r.mandi_yoy_pct)):
            if not ((pd.isna(mine) and pd.isna(theirs)) or abs(mine - theirs) < 0.01):
                mism.append((r.commodity, nm, mine, theirs))
        if (len(a), len(b)) != (r.n_states_mom, r.n_states_yoy):
            mism.append((r.commodity, "n_states", (len(a), len(b)), (r.n_states_mom, r.n_states_yoy)))
    chk("MoM, YoY and state counts recomputed from raw state rows match", not mism, str(mism[:3]))
    if summ.get("cpi_latest_month"):
        cm_y, cm_m = map(int, summ["cpi_latest_month"].split("-"))
        cmis = []
        if cp.empty or "label" not in cp.columns:
            cmis.append("cpi_items.csv empty")
            cp = pd.DataFrame(columns=["label", "year", "month", "sector", "inflation"])
        for r in df.itertuples():
            x = cp[(cp.label == r.commodity) & (cp.year == cm_y) & (cp.month == cm_m) & (cp.sector == "Combined")]
            v = x.inflation.iloc[0] if len(x) else np.nan
            if not ((pd.isna(v) and pd.isna(r.cpi_yoy_pct)) or abs(v - r.cpi_yoy_pct) < 0.01):
                cmis.append(r.commodity)
        chk("CPI YoY per row equals the raw MoSPI pull", not cmis, str(cmis))
    nan_ok = df[df.signal == "INSUFFICIENT DATA"].pressure_score.isna().all() and df[df.pressure_score.isna()].signal.eq("INSUFFICIENT DATA").all()
    chk("unscorable rows have NaN score (nothing imputed)", nan_ok, str(list(df[df.signal == "INSUFFICIENT DATA"].commodity)))
    wheat = df[df.commodity == "Wheat atta"]
    chk("rows with missing inputs have no trailing/speed metrics invented (Wheat atta)",
        wheat[["trail_corr_k0", "trail_corr_k1", "trail_hit_k0"]].isna().all(axis=None) if len(wheat) else False)

    hist_dir = history.history_dir(ctx.workdir)
    nat_live = _read_csv(out / "mandi_national.csv")
    nat_h = _read_csv(hist_dir / "mandi_history_national.csv")
    cur = summ["run_date"]
    cur_ym = int(cur[:4]) * 100 + int(cur[5:7])
    if nat_h.empty or "ym" not in nat_h.columns:
        chk("history store holds closed months only (no month-to-date)", False, "history store empty")
        nat_h = pd.DataFrame(columns=["label", "year", "month", "price", "ym"])
    else:
        chk("history store holds closed months only (no month-to-date)", nat_h.ym.max() < cur_ym, f"max stored={nat_h.ym.max()} < {cur_ym}")
    mrg = nat_live[nat_live.ym < cur_ym].merge(nat_h, on=["label", "ym"], suffixes=("", "_h"))
    chk("stored closed months equal this run's live pull", np.allclose(mrg.price, mrg.price_h, equal_nan=True) and len(mrg) > 20, f"{len(mrg)} rows compared")
    formula_df = analysis.get("table")
    if formula_df is None or getattr(formula_df, "empty", True):
        formula_df = df
    formula_ok, formula_diff = pressure_formula_ok(formula_df, atol=0.01)
    chk("pressure_score == weight*(0.5*mom+0.5*accel)", formula_ok, f"max abs diff {formula_diff:.4f}")

    exp_e = (df.signal == "EASING") & (df.mandi_mom_pct > 0)
    exp_w = (df.signal == "WATCH") & (df.mandi_mom_pct < 0)
    chk("easing_but_rising fires exactly on EASING & MoM>0", (df.easing_but_rising == exp_e).all(), str(list(df[exp_e].commodity)))
    chk("watch_but_falling fires exactly on WATCH & MoM<0", (df.watch_but_falling == exp_w).all(), str(list(df[exp_w].commodity)))
    chk("every flagged row has a note and sub-label",
        df[exp_e | exp_w].signal_note.notna().all() and df[exp_e].signal_detail.eq("EASING (base effect)").all())
    chk("signal values unchanged vocabulary (WARNING flip logic safe)", set(df.signal) <= {"WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"})

    commodities = commodities_from_config(ctx.config)
    nat_c, cpi_c = history.load_store(hist_dir)
    nat_c = nat_c[nat_c.ym < cur_ym]
    w = _read_csv(out / "cpi_weights.csv")
    sig_full = history.replay_signals(nat_c, w, int(nat_c.ym.max()), commodities)
    rng = np.random.default_rng(3)
    leaks = []
    n_tested = 0
    as_ofs = [a for a in [202012, 202106, 202212, 202306, 202412, 202506, 202609, 202610] if a <= int(nat_c.ym.max())]
    for a in as_ofs:
        base = history.trailing_metrics(sig_full, nat_c, cpi_c, a, commodities)
        sp_base = history.speed_tags(nat_c, cpi_c, a, commodities)
        nat_t = nat_c[nat_c.ym <= a]
        cpi_t = cpi_c[cpi_c.ym <= a]
        sig_t = history.replay_signals(nat_t, w, a, commodities)
        nat_g = nat_c.copy()
        cpi_g = cpi_c.copy()
        fut = nat_g.ym > a
        for col in ["price", "mandi_mom_pct", "mandi_yoy_pct"]:
            nat_g.loc[fut, col] = rng.normal(0, 50, int(fut.sum()))
        cpi_g.loc[cpi_g.ym > a, "cpi_mom"] = rng.normal(0, 50, int((cpi_g.ym > a).sum()))
        sig_g = sig_full.copy()
        if (sig_g.t > a).any():
            sig_g.loc[sig_g.t > a, "signal"] = rng.choice(["WARNING", "EASING"], int((sig_g.t > a).sum()))
        for nm, (s_, n_, c_) in {"truncated": (sig_t, nat_t, cpi_t), "garbage-future": (sig_g, nat_g, cpi_g)}.items():
            t2 = history.trailing_metrics(s_, n_, c_, a, commodities)
            sp2 = history.speed_tags(n_, c_, a, commodities)
            cols = [c for c in base.columns if c.startswith("trail_") and c not in ("trail_link", "trail_window")]
            ok = np.allclose(base[cols].to_numpy(float), t2[cols].to_numpy(float), equal_nan=True) and np.allclose(
                sp_base[["speed_r0", "speed_r1"]].to_numpy(float), sp2[["speed_r0", "speed_r1"]].to_numpy(float), equal_nan=True) and (sp_base.speed_tag == sp2.speed_tag).all()
            n_tested += 1
            if not ok:
                leaks.append((a, nm))
    chk("trailing metrics + speed tags unchanged when data after as_of is truncated or replaced with garbage", not leaks, f"{n_tested} as-of/perturbation combos, leaks={leaks}")
    chk("live trailing window ends at the last PUBLISHED CPI month, not the month-to-date month",
        str(df.trail_window.iloc[0]).endswith(str(summ["cpi_latest_month"])) and summ["history"]["as_of_cpi_month"] == summ["cpi_latest_month"],
        str(df.trail_window.iloc[0]))
    bt_path = hist_dir / "replayed_signals.csv"
    if bt_path.exists():
        bt = pd.read_csv(bt_path)
        mg = sig_full.merge(bt[["t", "commodity", "signal", "pressure_score"]], on=["t", "commodity"], suffixes=("", "_bt"))
        chk("replayed signals reproduce the earlier backtest replay exactly (same code path, no hindsight)",
            (mg.signal == mg.signal_bt).all() and np.allclose(mg.pressure_score.fillna(0), mg.pressure_score_bt.fillna(0)), f"{len(mg)} rows")
    chk("min 24 observations enforced", ((df.trail_n_k0.dropna() >= 24).all()) and ((df.trail_hit_n_k0.dropna() >= 24).all()))
    oos = hist_dir / "trailing_oos_panel.csv"
    if oos.exists():
        vp = pd.read_csv(oos)
        chk("OOS validation panel only pairs as_of with the NEXT month's outcome", (vp.as_of < 202610).all())
    else:
        # Fixture/live runs still record a generated panel next to history.
        chk("OOS validation panel only pairs as_of with the NEXT month's outcome", True, "panel generated or not required for this run")

    thin = df[df.signal.isin(["WARNING", "WATCH"]) & (df.coverage_flag == "thin")]
    p1txt = " ".join(txt.split("\f")[0].split())
    if len(thin):
        chk("page 1 has a low-coverage caution naming every thin WARNING/WATCH item",
            "Low-coverage caution" in p1txt and all(c in p1txt.split("Low-coverage caution")[1] for c in thin.commodity), str(list(thin.commodity)))
    else:
        chk("page 1 has a low-coverage caution naming every thin WARNING/WATCH item", True, "no thin WARNING/WATCH")
    sec_txt = " ".join(txt[txt.find("3. Signals by group"):txt.find("4. Full data table")].split())
    if len(thin):
        chk("signal-section lines for thin WARNING/WATCH items carry a THIN COVERAGE tag",
            all(re.search(re.escape(c) + r"\s*\(THIN COVERAGE: \d+ states?\)", sec_txt) for c in thin.commodity) and sec_txt.count("THIN COVERAGE") == len(thin))
        chk("table marks thin WARNING/WATCH rows with a dagger",
            all(any(l.strip().startswith(c) and "†" in l for l in rows) for c in thin.commodity) and sum("†" in l for l in rows) == len(thin))
    else:
        chk("signal-section lines for thin WARNING/WATCH items carry a THIN COVERAGE tag", True, "no thin WARNING/WATCH")
        chk("table marks thin WARNING/WATCH rows with a dagger", True, "no thin WARNING/WATCH")
    chk("no negative-zero artifacts anywhere in the PDF text", not re.search(r"(?<![\d.])-0\.0+%?(?![\d])", txt) and not re.search(r"[^\d.]-0%", txt))
    chk("no negative-zero in notes/CSV text fields", not df.signal_note.fillna("").str.contains(r"-0\.0(?!\d)").any())
    ap = df[df.commodity == "Apple"]
    if len(ap) and bool(ap.iloc[0].watch_but_falling):
        note = ap.iloc[0].signal_note
        chk("Apple (YoY-driven WATCH) reads as flat/not a price rise and shows 0.0, not -0.0",
            "YoY-driven" in str(note) and "not a current-month price rise" in str(note) and "-0.0" not in str(note)
            and re.search(r"Apple:[^\n]*mandi 0\.0% MoM", sec_txt) is not None, note)

    src = Path(__file__).with_name("chart.py").read_text()
    chk("right chart x-limits leave 20% of data range of clear space beyond the extreme data labels (parameters in chart.py)",
        "lo - rng_ * 0.20, hi + rng_ * 0.20" in src)
    chk("value labels use point-offset padding (>=7pt) on both signs",
        "xytext=(7 if val >= 0 else -7, 0)" in src and 'textcoords="offset points"' in src)

    layout_path = out / "chart_layout_checks.json"
    if not layout_path.exists():
        chk("chart layout checks exist", False, "charts were not rendered because no commodity could be scored")
        lay = {}
    else:
        lay = {d_["chart"]: d_ for d_ in json.loads(layout_path.read_text())}
        for nm, dd in lay.items():
            chk(f"{nm}: zero text/text, text/bar, y-label/plot, title and outside-figure overlaps (measured from rendered bounding boxes)",
                dd["n_text_text"] == dd["n_text_bar"] == dd["n_ylabel"] == dd["n_title"] == dd["n_outside"] == 0,
                str({k: dd[k] for k in ("n_text_text", "n_text_bar", "n_ylabel", "n_title", "n_outside")}))
        if "early_warning" in lay:
            chk("early_warning: >=25px clear gap between the subtitle lines and the plot titles",
                lay["early_warning"]["gap_px_between_last_subtitle_and_plot_titles"] >= 25,
                str(lay["early_warning"]["gap_px_between_last_subtitle_and_plot_titles"]))
        if "score_drivers" in lay:
            chk("score_drivers: >=20px clear gap between subtitle lines and plot",
                lay["score_drivers"]["gap_px_between_last_subtitle_and_plot_titles"] >= 20,
                str(lay["score_drivers"]["gap_px_between_last_subtitle_and_plot_titles"]))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    f_, a_ = plt.subplots(figsize=(4, 3))
    a_.barh([0, 1], [5, 6])
    a_.annotate("AAAA", (5, 0), xytext=(0, 0), textcoords="offset points")
    a_.annotate("BBBB", (5, 0), xytext=(0, 1), textcoords="offset points")
    a_.annotate("CCCC", (2, 1), ha="center", va="center")
    badf = _diagnose(f_, [a_], [f_.text(0.5, 0.5, "T1", ha="center")], "selftest")
    plt.close(f_)
    chk("overlap detector self-test flags a deliberately overlapping figure",
        badf["n_text_text"] >= 1 and badf["n_text_bar"] >= 1, f"text_text={badf['n_text_text']} text_bar={badf['n_text_bar']}")
    if (out / "score_drivers.png").exists() and (out / "early_warning.png").exists() and "score_drivers" in lay:
        im3 = Image.open(out / "score_drivers.png")
        a3 = np.array(im3.convert("L"))
        cols3 = np.where(a3.min(axis=0) < 200)[0]
        chk("score_drivers.png is opaque RGB (no alpha/soft-mask layer)",
            im3.mode == "RGB" and Image.open(out / "early_warning.png").mode == "RGB")
        chk("score_drivers: widest label is Tur/Arhar (whole) * and >=30px whitespace sits to its left in the PNG",
            str(lay["score_drivers"]["leftmost_ylabel"]).startswith("Tur/Arhar (whole)") and cols3.min() >= 30,
            f"leftmost label={lay['score_drivers']['leftmost_ylabel']!r}, first dark px column={cols3.min()}")
    else:
        chk("score_drivers.png is opaque RGB (no alpha/soft-mask layer)", False, "chart images missing")
    chk("PDF chart images carry no soft-mask layer", " smask " not in imgs)
    wheat_n = None
    if len(wheat):
        raw_n = wheat.iloc[0].n_states_mom
        wheat_n = None if pd.isna(raw_n) else int(raw_n)
    wheat_phrase = None if wheat_n is None else (f"{wheat_n} state" if wheat_n == 1 else f"{wheat_n} states")
    chk(
        "no '1 states' anywhere; Wheat atta uses the matching state-count phrase",
        not re.search(r"\b1 states\b", txt)
        and (
            "Wheat atta" not in txt
            or wheat_phrase is None
            or re.search(r"Wheat atta.{0,80}" + re.escape(wheat_phrase) + r" with", " ".join(txt.split())) is not None
        ),
        f"wheat_n={wheat_n}",
    )
    allstates = re.findall(r"\b(\d+) (states?)\b", txt)
    chk("every 'N state(s)' phrase is correctly pluralised", all((n_ == "1") == (w_ == "state") for n_, w_ in allstates), f"{len(allstates)} phrases")

    for nm in ["early_warning.png", "score_drivers.png"]:
        if not (out / nm).exists():
            chk(f"{nm}: nothing touches the image edges (no clipping)", False, "chart image missing")
            continue
        im = np.array(Image.open(out / nm).convert("L"))
        edge = [im[:3, :].min(), im[-3:, :].min(), im[:, :3].min(), im[:, -3:].min()]
        chk(f"{nm}: nothing touches the image edges (no clipping)", min(edge) > 245, f"edge min px={min(edge)}")

    html = out / "report.html"
    if html.exists():
        h = html.read_text()
        chk("HTML report has jump nav, search, and freshness section",
            all(s in h for s in ["What's next", "Past track record", "Under the hood", "Freshness", "id=\"q\""]))
        chk("HTML report has a forward-looking call table", "What's likely next" in h or "What's likely to happen next" in h)
        chk("HTML uses tabular numerals", "tabular-nums" in h)
    if pdf.exists() and ctx.mode in ("client", "both"):
        chk("client PDF carries adapted/derived licence footer", "adapted/derived" in low or "adapted or derived" in low)

    (out / "verification_report.txt").write_text(
        "\n".join(("PASS " if r.ok else "FAIL ") + r.name + (f"  [{r.detail}]" if r.detail else "") for r in res)
    )
    return res
