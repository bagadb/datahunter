"""Matplotlib charts for the early-warning report.

make_chart(...) writes early_warning.png, score_drivers.png and chart_layout_checks.json.
Layout diagnostics are measured on rendered bounding boxes. PNGs are opaque RGB.
"""
import json
from itertools import combinations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.patches as mpatches  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from products.food_intelligence.fmt import nstates, sgn  # noqa: E402

COLORS = {"WARNING": "#C62828", "WATCH": "#E67E00", "EASING": "#2E7D32", "INSUFFICIENT DATA": "#9CA3AF"}
NAVY = "#12263F"
DPI = 160


def _subtitle(counts):
    scored = counts["total"] - counts["INSUFFICIENT DATA"]
    s = (f"{scored} scored: {counts['WARNING']} WARNING | {counts['WATCH']} WATCH | {counts['EASING']} EASING "
         f"({counts['EASING_base_effect']} of them on base effect, prices still rising MoM)")
    if counts["INSUFFICIENT DATA"]:
        s += f" | {counts['INSUFFICIENT DATA']} not scored (insufficient data)"
    return s


def _head(fig, counts, mandi_ym, cpi_ym, partial, headline):
    mm = f"{mandi_ym[0]}-{mandi_ym[1]:02d}"
    cm = f"{cpi_ym[0]}-{cpi_ym[1]:02d}" if cpi_ym else "n/a"
    basis = "MONTH-TO-DATE (partial month)" if partial else "closed month"
    t = [fig.text(0.5, 0.990, headline, ha="center", va="top", fontsize=14, weight="bold", color=NAVY),
         fig.text(0.5, 0.958, f"Mandi {mm}: {basis}  vs  last official CPI {cm}", ha="center", va="top", fontsize=10.5,
                  color="#B45309" if partial else "#333", weight="bold"),
         fig.text(0.5, 0.934, _subtitle(counts), ha="center", va="top", fontsize=9, color="#444")]
    return t


def _sig_label(r):
    lab = "EASING (base effect)" if r.easing_but_rising else ("WATCH (YoY-driven)" if r.watch_but_falling else r.signal)
    if r.signal in ("WARNING", "WATCH") and getattr(r, "coverage_flag", "ok") == "thin":
        lab += f" - THIN: {nstates(r.n_states_mom)}"
    return lab


def _bb(a, pad=0.0):
    b = a.get_window_extent()
    return (b.x0 - pad, b.y0 - pad, b.x1 + pad, b.y1 + pad)


def _ov(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _diagnose(fig, axes, fig_texts, name):
    fig.canvas.draw()
    W, H = fig.canvas.get_width_height()
    out = {"chart": name, "text_text_overlaps": [], "text_bar_overlaps": [], "ylabel_vs_plot_overlaps": [],
           "title_collisions": [], "outside_figure": []}
    for ax in axes:
        texts = [t for t in ax.texts if t.get_text()]
        tb = [(t.get_text(), _bb(t, 1.0)) for t in texts]
        for (a, ba), (b, bb_) in combinations(tb, 2):
            if _ov(ba, bb_):
                out["text_text_overlaps"].append([a, b])
        bars = [p for p in ax.patches if isinstance(p, mpatches.Rectangle) and p.get_width() != 0 and p.get_height() != 0]
        for t, bt in tb:
            for p in bars:
                if _ov(bt, _bb(p)):
                    out["text_bar_overlaps"].append([t])
                    break
        axbb = _bb(ax)
        for yl in ax.get_yticklabels():
            if not yl.get_text():
                continue
            b = _bb(yl)
            if b[2] > axbb[0] - 4 or any(_ov(b, _bb(p)) for p in bars):
                out["ylabel_vs_plot_overlaps"].append(yl.get_text())
            if b[0] < 0 or b[1] < 0 or b[2] > W or b[3] > H:
                out["outside_figure"].append(yl.get_text())
        for t, bt in tb:
            if bt[0] < axbb[0] - 4 and bt[2] < axbb[0]:
                pass
            if bt[0] < 0 or bt[2] > W:
                out["outside_figure"].append(t)
    items = [(t.get_text()[:40], _bb(t, 1.0)) for t in fig_texts]
    for ax in axes:
        if ax.get_title():
            items.append((ax.get_title()[:40], _bb(ax.title, 1.0)))
    for (a, ba), (b, bb_) in combinations(items, 2):
        if _ov(ba, bb_):
            out["title_collisions"].append([a, b])
    for a, ba in items[: len(fig_texts)]:
        for ax in axes:
            if _ov(ba, _bb(ax)):
                out["title_collisions"].append([a, "plot area"])
    low = min(b[1] for _, b in items[: len(fig_texts)])
    top_ax = max(max(_bb(ax.title)[3] if ax.get_title() else 0, _bb(ax)[3]) for ax in axes)
    out["gap_px_between_last_subtitle_and_plot_titles"] = round(float(low - top_ax), 1)
    yl_all = [(yl.get_text(), _bb(yl)[0]) for ax in axes for yl in ax.get_yticklabels() if yl.get_text()]
    out["leftmost_ylabel"] = min(yl_all, key=lambda t: t[1])[0] if yl_all else None
    out["n_text_text"] = len(out["text_text_overlaps"]); out["n_text_bar"] = len(out["text_bar_overlaps"])
    out["n_ylabel"] = len(out["ylabel_vs_plot_overlaps"]); out["n_title"] = len(out["title_collisions"])
    out["n_outside"] = len(out["outside_figure"])
    return out


def _save_rgb(fig, path):
    fig.savefig(path, dpi=DPI, bbox_inches="tight", pad_inches=0.3, facecolor="white")
    Image.open(path).convert("RGB").save(path)


def make_chart(table, out_dir, counts, mandi_ym, cpi_ym, partial):
    d = table.dropna(subset=["pressure_score"]).sort_values("pressure_score", ascending=True).reset_index(drop=True)
    n = len(d)
    y = np.arange(n)
    mm = f"{mandi_ym[0]}-{mandi_ym[1]:02d}"
    cm = f"{cpi_ym[0]}-{cpi_ym[1]:02d}" if cpi_ym else "n/a"
    diags = []

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 9.2), gridspec_kw={"width_ratios": [1.15, 1], "wspace": 0.42})
    cols = [COLORS[s] for s in d.signal]
    bars = a1.barh(y, d.pressure_score, color=cols, edgecolor=["white"] * n, height=0.72)
    for b, e in zip(bars, d.easing_but_rising):
        b.set_hatch("///" if e else "")
    a1.set_yticks(y, d.commodity, fontsize=10)
    a1.tick_params(axis="y", length=0, pad=9)
    a1.axvline(0, color="black", lw=0.8)
    span = max(abs(d.pressure_score.max()), abs(d.pressure_score.min()), 1e-6)
    pad = span * 0.62
    a1.set_xlim(d.pressure_score.min() - pad if d.pressure_score.min() < 0 else -span * 0.1, d.pressure_score.max() + pad)
    for yy, (v, r) in enumerate(zip(d.pressure_score, d.itertuples())):
        thin = r.signal in ("WARNING", "WATCH") and r.coverage_flag == "thin"
        a1.annotate(_sig_label(r), (v, yy), xytext=(7 if v >= 0 else -7, 0), textcoords="offset points", va="center",
                    ha="left" if v >= 0 else "right", fontsize=8.5, color="#B45309" if thin else "#222", weight="bold" if thin else "normal")
    a1.set_xlabel("Pressure score = CPI weight % x (0.5 x mandi MoM % + 0.5 x YoY acceleration pp)", fontsize=9)
    a1.set_title("Pressure score (higher = more upside risk to food CPI)", fontsize=11, pad=12)
    a1.set_ylim(-0.7, n - 0.3)
    a1.grid(axis="x", color="#E5E7EB", lw=0.6); a1.set_axisbelow(True)
    handles = [mpatches.Patch(color=COLORS["WARNING"], label="WARNING"), mpatches.Patch(color=COLORS["WATCH"], label="WATCH"),
               mpatches.Patch(color=COLORS["EASING"], label="EASING"),
               mpatches.Patch(facecolor=COLORS["EASING"], hatch="///", edgecolor="white", label="EASING on base effect (MoM > 0)")]
    a1.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=2, fontsize=8.5, frameon=False)

    h = 0.48
    mv, cv = d.mandi_yoy_pct.values, d.cpi_yoy_pct.values
    a2.barh(y + h / 2, mv, height=h * 0.80, color="#1F77B4", label=f"Mandi YoY % ({mm}{', month-to-date' if partial else ''})")
    a2.barh(y - h / 2, cv, height=h * 0.80, color="#9467BD", label=f"Official CPI YoY % ({cm})")
    a2.set_yticks(y, d.commodity, fontsize=10)
    a2.tick_params(axis="y", length=0, pad=9)
    a2.axvline(0, color="black", lw=0.8)
    lo, hi = np.nanmin(np.r_[mv, cv, 0]), np.nanmax(np.r_[mv, cv, 0])
    rng_ = hi - lo if hi != lo else 1.0
    a2.set_xlim(lo - rng_ * 0.20, hi + rng_ * 0.20)
    for yy in range(n):
        for val, off in ((mv[yy], h / 2), (cv[yy], -h / 2)):
            if np.isnan(val):
                continue
            a2.annotate(f"{sgn(val, 0)}%", (val, yy + off), xytext=(7 if val >= 0 else -7, 0), textcoords="offset points",
                        va="center", ha="left" if val >= 0 else "right", fontsize=8, color="#222")
    a2.set_xlabel("Year-on-year change, %", fontsize=9)
    a2.set_title("Wholesale YoY now vs last official CPI YoY", fontsize=11, pad=12)
    a2.set_ylim(-0.7, n - 0.3)
    a2.grid(axis="x", color="#E5E7EB", lw=0.6); a2.set_axisbelow(True)
    a2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=1, fontsize=8.5, frameon=False)
    head = _head(fig, counts, mandi_ym, cpi_ym, partial, "India food-inflation early warning")
    fig.text(0.01, 0.006, "Sources: Agmarknet 2.0 (DMI, MoA&FW) state-wise monthly wholesale prices; MoSPI CPI (2024=100) and item weights. "
             "Mandi YoY compares the (partial) current month with the full month a year earlier.", fontsize=7.5, color="#555")
    fig.subplots_adjust(left=0.105, right=0.985, top=0.855, bottom=0.15)
    diags.append(_diagnose(fig, [a1, a2], head, "early_warning"))
    _save_rgb(fig, out_dir / "early_warning.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9.6, 7.9))
    w = d.cpi_weight_pct.values
    t_mom = w * 0.5 * d.mandi_mom_pct.values
    t_acc = w * 0.5 * d.yoy_accel_pp.values
    ax.barh(y, t_mom, height=0.62, color="#2563EB", label="This month's mandi price move (MoM term)")
    left = np.where((t_mom >= 0) == (t_acc >= 0), t_mom, 0)
    ax.barh(y, t_acc, left=left, height=0.62, color="#F59E0B", label="YoY acceleration since last CPI month (base-effect term)")
    ax.scatter(d.pressure_score, y, marker="D", s=26, color="black", zorder=5, label="Total pressure score")
    ax.set_yticks(y, [f"{c}{'  *' if e else ''}" for c, e in zip(d.commodity, d.easing_but_rising)], fontsize=10)
    ax.tick_params(axis="y", length=0, pad=10)
    ax.axvline(0, color="black", lw=0.8)
    allv = np.r_[t_mom, t_acc, t_mom + t_acc]
    ax.set_xlim(allv.min() - abs(allv).max() * 0.08, allv.max() + abs(allv).max() * 0.08)
    ax.set_ylim(-0.7, n - 0.3)
    ax.set_xlabel("Contribution to pressure score (score points)", fontsize=9)
    ax.grid(axis="x", color="#E5E7EB", lw=0.6); ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=1, fontsize=8.5, frameon=False)
    head2 = [fig.text(0.5, 0.990, "What drives each pressure score", ha="center", va="top", fontsize=14, weight="bold", color=NAVY),
             fig.text(0.5, 0.958, "* = EASING on base effect: the YoY term pulls the score negative even though mandi prices rose this month",
                      ha="center", va="top", fontsize=8.6, color="#444"),
             fig.text(0.5, 0.934, _subtitle(counts), ha="center", va="top", fontsize=8.2, color="#444")]
    fig.subplots_adjust(left=0.25, right=0.97, top=0.885, bottom=0.15)
    diags.append(_diagnose(fig, [ax], head2, "score_drivers"))
    _save_rgb(fig, out_dir / "score_drivers.png")
    plt.close(fig)
    (out_dir / "chart_layout_checks.json").write_text(json.dumps(diags, indent=1))
    return diags
