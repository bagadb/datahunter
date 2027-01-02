"""Institutional client/personal PDF. Every number is generated from run outputs."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate, Frame, Image, KeepTogether, NextPageTemplate, PageBreak,
    PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from engine.pdf.builder import LICENCE_FOOTER, client_footer_html
from products.food_intelligence.fmt import nstates, nstates_count, sgn

NAVY = colors.HexColor("#0F1C2E")
RED = colors.HexColor("#B42318")
ORG = colors.HexColor("#B45309")
GRN = colors.HexColor("#1F7A4D")
GREY = colors.HexColor("#5C6570")
LIGHT = colors.HexColor("#F4F1EA")
AMBER = colors.HexColor("#B45309")
AMBER_BG = colors.HexColor("#F8EBD3")
RULE = colors.HexColor("#E4E0D8")
SC = {"WARNING": RED, "WATCH": ORG, "EASING": GRN, "INSUFFICIENT DATA": GREY}


def hexs(c):
    return "#" + c.hexval()[2:]


def xml(text) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def S(name, **k):
    return ParagraphStyle(name, fontName=k.pop("fn", "Helvetica"), **k)


h1 = S("h1", fn="Helvetica-Bold", fontSize=13, leading=16, textColor=NAVY, spaceBefore=10, spaceAfter=6)
bul = S("bul", fontSize=8.7, leading=11.6, leftIndent=12, bulletIndent=2, spaceAfter=2.4)
small = S("s", fontSize=7.6, leading=9.8, textColor=GREY, spaceBefore=3)
grp = S("grp", fontSize=10, leading=13.2, spaceBefore=8, spaceAfter=3)


def f(x, d=1, sign=False, suf=""):
    if x is None or pd.isna(x):
        return "n/a"
    return (sgn(x, d) if sign else f"{round(float(x), d) + 0.0:.{d}f}") + suf


def names(d, k=None):
    n = list(d.commodity)
    return ", ".join(n[:k]) + (f" (+{len(n) - k} more)" if k and len(n) > k else "")


def load(out_dir):
    out_dir = Path(out_dir)
    df = pd.read_csv(out_dir / "pressure_scores.csv")
    summ = json.loads((out_dir / "run_summary.json").read_text())
    ctx_path = out_dir / "signal_context.csv"
    if ctx_path.exists() and ctx_path.stat().st_size > 1:
        try:
            ctx = pd.read_csv(ctx_path)
        except pd.errors.EmptyDataError:
            ctx = pd.DataFrame()
    else:
        ctx = pd.DataFrame()
    df["pressure_score"] = pd.to_numeric(df.pressure_score)
    df = df.sort_values("pressure_score", ascending=False, na_position="last").reset_index(drop=True)
    for c in ("easing_but_rising", "watch_but_falling", "mandi_is_partial"):
        if c in df.columns:
            df[c] = df[c].astype(str).str.lower().eq("true")
    return df, summ, ctx


def make_counts(df):
    c = {k: int((df.signal == k).sum()) for k in ["WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"]}
    c["EASING_base_effect"] = int(df.easing_but_rising.sum())
    c["WATCH_yoy_driven"] = int(df.watch_but_falling.sum())
    c["total"] = int(len(df))
    c["scored"] = c["total"] - c["INSUFFICIENT DATA"]
    return c


def _freshness_badge(summ):
    fr = summ.get("freshness") or {}
    bits = []
    for key, label in (("agmarknet", "Mandi"), ("mospi_cpi", "CPI"), ("cckp", "Rain"), ("data_gov_in", "DGI")):
        row = fr.get(key) or (summ.get("sources") or {}).get(key) or {}
        lu = row.get("last_updated") or row.get("latest") or row.get("last_month") or "n/a"
        bits.append(f"{label} {lu}")
    return " · ".join(bits)


def build_report(out_dir, pdf_path, mode="client"):
    out_dir = Path(out_dir)
    df, summ, ctx = load(out_dir)
    cnt = make_counts(df)
    thin_sw = df[df.signal.isin(["WARNING", "WATCH"]) & (df.coverage_flag == "thin")]
    commercial = mode == "client"

    def weak_track_txt(r):
        if r.signal != "WARNING" or not isinstance(getattr(r, "trail_link", None), str):
            return None
        if str(r.trail_link).lower() != "weak" or pd.isna(r.trail_corr_k0) or pd.isna(getattr(r, "trail_hit_k0", np.nan)):
            return None
        return f"weak tracking: r={f(r.trail_corr_k0, 2)}, {f(r.trail_hit_k0 * 100, 0)}% direction hit"

    def tag(r):
        bits = []
        if r.coverage_flag == "thin" and r.signal in ("WARNING", "WATCH"):
            bits.append(f"THIN COVERAGE: {nstates(r.n_states_mom)}")
        wt = weak_track_txt(r)
        if wt:
            bits.append(wt)
        if not bits:
            return ""
        return " <font color='#B45309'><b>(" + "; ".join(bits) + ")</b></font>"

    def nm_tag(d):
        return ", ".join(f"{r.commodity}{tag(r)}" for r in d.itertuples())

    partial = bool(summ.get("mandi_latest_is_month_to_date"))
    mm_, cm_ = summ.get("mandi_latest_month"), summ.get("cpi_latest_month")
    rdate = datetime.strptime(summ["run_date"], "%Y-%m-%d")
    dstr = f"{rdate.day} {rdate:%b %Y}"
    basis_txt = "MONTH-TO-DATE, partial month" if partial else "closed month"
    food = next((h for h in summ.get("cpi_headline") or [] if h.get("code") == "01.1"), None)
    hist = summ.get("history", {})
    version = summ.get("code_version") or "0.1.0"
    badge = _freshness_badge(summ)

    def header_footer(c, doc):
        c.saveState()
        w, h = c._pagesize
        if doc.page > 1:
            c.setFillColor(NAVY)
            c.rect(0, h - 13 * mm, w, 13 * mm, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(16 * mm, h - 8.2 * mm, "India Food-Inflation Early-Warning Report")
            c.setFont("Helvetica", 8)
            c.drawRightString(w - 16 * mm, h - 8.2 * mm, f"{dstr}  |  v{version}  |  mandi {mm_} vs CPI {cm_}")
        foot_y = 20 * mm if commercial else 14 * mm
        c.setStrokeColor(RULE)
        c.line(16 * mm, foot_y, w - 16 * mm, foot_y)
        c.setFillColor(GREY)
        c.setFont("Helvetica", 7)
        c.drawString(16 * mm, (foot_y - 4.2 * mm), f"Freshness: {badge}")
        c.drawRightString(w - 16 * mm, (foot_y - 4.2 * mm), f"Page {doc.page}")
        if commercial:
            ft = ParagraphStyle("ft", fontName="Helvetica", fontSize=6.0, leading=7.3, textColor=GREY)
            para = Paragraph(client_footer_html(), ft)
            para.wrap(w - 48 * mm, 14 * mm)
            para.drawOn(c, 16 * mm, 4.8 * mm)
        else:
            c.setFont("Helvetica", 7)
            c.drawString(16 * mm, 8 * mm, "Personal exploratory brief. Real API data only; missing = n/a, never filled.")
        c.restoreState()

    bottom = 24 * mm if commercial else 18 * mm
    doc = BaseDocTemplate(
        str(pdf_path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=20 * mm, bottomMargin=bottom,
        title="India Food-Inflation Early-Warning Report", author="Data Hunter",
    )
    fp = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="fp",
               leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    LW, LH = landscape(A4)
    fl = Frame(14 * mm, bottom, LW - 28 * mm, LH - 20 * mm - bottom, id="fl",
               leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([
        PageTemplate(id="port", frames=[fp], onPage=header_footer, pagesize=A4),
        PageTemplate(id="land", frames=[fl], onPage=header_footer, pagesize=landscape(A4)),
    ])
    W = doc.width
    st = []

    tb = Table([[Paragraph(
        '<font color="#C9B89A" size=8>DATA HUNTER  ·  INSTITUTIONAL RESEARCH NOTE</font><br/><br/>'
        '<font color="white" size=20><b>India Food-Inflation<br/>Early-Warning Report</b></font><br/><br/>'
        f'<font color="#E6E0D4" size="9.5">{dstr}  ·  Prepared by Data Hunter  ·  v{version}</font><br/>'
        f'<font color="#E6E0D4" size="9.5">Mandi prices: {mm_} ({basis_txt})  ·  Latest official CPI: {cm_}</font><br/>'
        f'<font color="#C9B89A" size="8">Source freshness: {badge}</font>',
        S("t", fontSize=10, leading=22))]], colWidths=[W])
    tb.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 16),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
    ]))
    st += [tb, Spacer(1, 8)]
    if partial:
        bn = Table([[Paragraph(
            f"<b>Month-to-date notice.</b> The latest mandi month ({mm_}) is a <b>partial-month snapshot as of {dstr}</b>, not a closed month. "
            f"Its MoM compares the partial month with the full prior month, and its YoY compares it with the full month a year earlier. "
            f"Every {mm_} figure in this report is month-to-date; the latest <i>closed</i> mandi month is shown only in the historical context.",
            S("w", fontSize=8.4, leading=11.2, textColor=colors.HexColor("#78350F")))]], colWidths=[W])
        bn.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), AMBER_BG), ("BOX", (0, 0), (-1, -1), 0.6, AMBER),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        st += [bn, Spacer(1, 8)]

    headline = xml(summ.get("catchy_headline") or "")
    layman = xml(summ.get("layman_summary") or "")
    if headline or layman:
        meaning = Table([[Paragraph(
            '<font color="#5C6570" size="8">WHAT THIS ACTUALLY MEANS</font><br/><br/>'
            f'<font color="#0F1C2E" size="13"><b>{headline}</b></font><br/><br/>'
            f'<font color="#2B3138" size="9">{layman}</font>',
            S("meaning", fontSize=9, leading=12.4),
        )]], colWidths=[W])
        meaning.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FBFAF7")),
            ("BOX", (0, 0), (-1, -1), 0.5, RULE),
            ("LINEBEFORE", (0, 0), (0, -1), 3, NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        st += [meaning, Spacer(1, 8)]

    def tile(num, col, lab, sub=""):
        return Paragraph(
            f'<font size=20 color="{col}"><b>{num}</b></font><br/><font size=8 color="#444">{lab}</font>'
            + (f'<br/><font size=7 color="#777">{sub}</font>' if sub else ""),
            S("k", alignment=1, leading=22),
        )

    cells = [
        tile(cnt["WARNING"], hexs(RED), "WARNING"),
        tile(cnt["WATCH"], hexs(ORG), "WATCH"),
        tile(cnt["EASING"], hexs(GRN), "EASING", f"{cnt['EASING_base_effect']} on base effect"),
        tile(f(food["inflation"], 2, suf="%") if food else "n/a", "#0F1C2E", f"Official CPI Food, {cm_} (YoY)"),
    ]
    kt = Table([cells], colWidths=[W / 4] * 4)
    kt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("LINEAFTER", (0, 0), (-2, -1), 0.4, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.4, RULE),
    ]))
    unscored = df[df.signal == "INSUFFICIENT DATA"]
    cap = f"{cnt['total']} commodities tracked: {cnt['scored']} scored ({cnt['WARNING']} + {cnt['WATCH']} + {cnt['EASING']})"
    if cnt["INSUFFICIENT DATA"]:
        cap += f", {cnt['INSUFFICIENT DATA']} not scored ({names(unscored)}: insufficient data)"
    st += [kt, Paragraph(cap + ".", small)]

    caveat_bits = []
    if len(thin_sw):
        items = "; ".join(
            f"<b>{r.commodity}</b> ({r.signal}, {nstates(r.n_states_mom)} reporting vs ~{f(r.typical_states_12m, 0)} typical)"
            for r in thin_sw.itertuples()
        )
        caveat_bits.append(
            f"<b>Low-coverage caution.</b> {len(thin_sw)} of the {cnt['WARNING'] + cnt['WATCH']} WARNING/WATCH signals rest on thin state coverage: {items}. "
            "With so few states the national average is noisy, and a single state's move can create or remove the signal. "
            "Treat these lines as low-confidence and do not rely on them alone; they are also tagged THIN COVERAGE in the signal section and marked with a dagger in the table."
        )
    weak_w = df[(df.signal == "WARNING") & (df.trail_link.astype(str).str.lower() == "weak")] if "trail_link" in df.columns else df.iloc[0:0]
    if len(weak_w):
        items = "; ".join(
            f"<b>{r.commodity}</b> (WARNING, r={f(r.trail_corr_k0, 2)}, {f(r.trail_hit_k0 * 100, 0)}% direction hit"
            + (f", n={int(r.trail_hit_n_k0)}" if pd.notna(r.trail_hit_n_k0) else "") + ")"
            for r in weak_w.itertuples()
        )
        caveat_bits.append(
            f"<b>Weak-tracking caution.</b> {items}. The Tracking column bins same-month r of mandi MoM with CPI MoM "
            "(strong &gt;= 0.7, moderate 0.4 to 0.7, weak below 0.4). Do not read this WARNING as a strong historical "
            "link between mandi and CPI for that item."
        )
    if caveat_bits:
        tc = Table([[Paragraph("<br/>".join(caveat_bits), S("tc", fontSize=8.1, leading=10.6, textColor=colors.HexColor("#7F1D1D")))]], colWidths=[W])
        tc.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8E6E4")),
            ("BOX", (0, 0), (-1, -1), 0.6, RED),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        st += [Spacer(1, 6), tc]

    copy = summ.get("report_copy") or {}
    backtest = summ.get("backtest") or {}
    calls = ((backtest.get("today") or {}).get("calls") or [])
    if calls:
        st.append(Paragraph("What's likely to happen next", h1))
        st.append(Paragraph(xml((copy.get("layer1_whats_coming") or summ.get("layman_summary") or "")), S("l1", fontSize=9, leading=12)))
        call_header = ["Food", "Call", "Leading signal", "Past hit rate"]
        call_data = [call_header]
        for row in calls:
            hit = row.get("same_direction_hit_rate_pct")
            n = row.get("same_direction_calls_tested")
            if hit is None:
                hit = row.get("commodity_hit_rate_next_release_pct")
                n = row.get("commodity_calls_tested")
            hit_txt = "n/a" if hit is None else f"{hit}% (n={n})"
            call_data.append([
                str(row.get("commodity") or ""),
                str(row.get("call") or ""),
                str(row.get("leading_signal") or "n/a"),
                hit_txt,
            ])
        ct = Table(call_data, colWidths=[W * 0.22, W * 0.24, W * 0.34, W * 0.20])
        ct.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.2),
            ("GRID", (0, 0), (-1, -1), 0.3, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        st += [ct, Spacer(1, 8)]
        layer2 = copy.get("layer2_why_and_business") or {}
        layer3 = copy.get("layer3_track_record") or {}
        overall = ((backtest.get("overall") or {}).get("next_release") or {})
        span = backtest.get("backtest_span") or {}
        st.append(Paragraph("The leading trends behind these calls", h1))
        st.append(Paragraph(xml(layer2.get("why") or ""), S("why", fontSize=8.6, leading=11.4)))
        st.append(Paragraph(xml(layer2.get("business") or ""), S("biz", fontSize=8.6, leading=11.4)))
        st.append(Paragraph("If this process ran in the past, would it have been right?", h1))
        st.append(Paragraph(xml(layer3.get("summary") or ""), S("bt", fontSize=8.6, leading=11.4)))
        st.append(Paragraph(xml(layer3.get("examples") or ""), S("ex", fontSize=8.6, leading=11.4)))
        st.append(Paragraph(xml(layer3.get("limits") or ""), S("lim", fontSize=8.6, leading=11.4)))
        st.append(Paragraph(
            f"Window {span.get('first_decision_month') or 'n/a'} to {span.get('last_decision_month') or 'n/a'}: "
            f"{overall.get('correct') if overall.get('correct') is not None else 'n/a'} of {overall.get('calls') if overall.get('calls') is not None else 'n/a'} directional calls right "
            f"({overall.get('hit_rate_pct') if overall.get('hit_rate_pct') is not None else 'n/a'}%). Always saying pricier: {overall.get('baseline_always_pricier_pct') if overall.get('baseline_always_pricier_pct') is not None else 'n/a'}%. "
            f"Pricier calls {overall.get('pricier_hit_rate_pct') if overall.get('pricier_hit_rate_pct') is not None else 'n/a'}%. Cool-off calls {overall.get('cheaper_hit_rate_pct') if overall.get('cheaper_hit_rate_pct') is not None else 'n/a'}%.",
            small,
        ))
        hits = backtest.get("hits_and_misses") or []
        if hits:
            hm = [["Food", "Month", "Call", "Next shop move %", "Verdict"]]
            for row in hits[:8]:
                hm.append([
                    str(row.get("commodity") or ""),
                    str(row.get("decision_month") or ""),
                    str(row.get("call") or ""),
                    str(row.get("next_retail_monthly_change_pct") if row.get("next_retail_monthly_change_pct") is not None else "n/a"),
                    str(row.get("verdict") or ""),
                ])
            ht = Table(hm, colWidths=[W * 0.24, W * 0.18, W * 0.26, W * 0.16, W * 0.16])
            ht.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.2),
                ("GRID", (0, 0), (-1, -1), 0.3, RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            st += [Spacer(1, 6), ht, Spacer(1, 8)]

    st.append(Paragraph("1. Summary", h1))
    W_ = df[df.signal == "WARNING"]
    WT = df[df.signal == "WATCH"]
    E_ = df[df.signal == "EASING"]
    EB = E_[E_.easing_but_rising]
    EP = E_[~E_.easing_but_rising]
    top = df[df.signal != "INSUFFICIENT DATA"].head(3)

    def top_note(r):
        extra = ""
        if r.coverage_flag == "thin":
            extra += "; thin coverage, " + nstates(r.n_states_mom)
        wt = weak_track_txt(r)
        if wt:
            extra += "; " + wt
        return (f"<b>{r.commodity}</b> (score {sgn(r.pressure_score, 2)}, {r.signal}{extra}, "
                f"mandi {sgn(r.mandi_mom_pct, 1)}% MoM, {sgn(r.mandi_yoy_pct, 0)}% YoY)")

    topl = "; ".join(top_note(r) for r in top.itertuples())
    pts = [
        f"<b>Signals.</b> {cnt['WARNING']} WARNING ({nm_tag(W_) or 'no items'}), {cnt['WATCH']} WATCH and {cnt['EASING']} EASING. "
        f"Of the EASING, <b>{cnt['EASING_base_effect']}</b> are <b>base-effect EASING</b> ({names(EB) or 'no items'}): wholesale YoY inflation is cooling, "
        f"but the mandi price <b>still rose this month</b>, so they are not clear relief."
    ]
    pts.append(f"<b>Largest upside pressure by score:</b> {topl}.")
    if len(top) and top.iloc[0].signal != "WARNING":
        r0 = top.iloc[0]
        pts[-1] += f" {r0.commodity} ranks first but is only {r0.signal} because its mandi rise this month ({sgn(r0.mandi_mom_pct, 1)}%) is below the 5% WARNING trigger."
    cool = EP.sort_values("pressure_score").head(3)
    if len(cool):
        pts.append("<b>Clearest cooling</b> (EASING with falling or flat mandi prices): " + "; ".join(
            f"<b>{r.commodity}</b> ({sgn(r.mandi_mom_pct, 1)}% MoM, score {sgn(r.pressure_score, 2)})" for r in cool.itertuples()) + ".")
    if len(ctx):
        c = ctx.set_index("group")

        def g(name, col):
            return c.loc[name, col] if name in c.index else np.nan

        pts.append(
            f"<b>What history says</b> (replaying this signal on {hist.get('first_month', '?')} to {hist.get('last_month', '?')}; descriptive, closed months): "
            f"after a <b>WARNING</b> the official CPI price of the item rose in <b>{f(g('WARNING', 'pct_cpi_up_k0'), 0)}%</b> of cases "
            f"(n={int(g('WARNING', 'n_k0')) if pd.notna(g('WARNING', 'n_k0')) else 0}), with a median move of <b>{f(g('WARNING', 'median_cpi_mom_k0'), 1, True)}%</b> in the matching CPI print. "
            f"After a <b>base-effect EASING</b>, CPI still rose in <b>{f(g('EASING (base effect, MoM>0)', 'pct_cpi_up_k0'), 0)}%</b> of cases "
            f"(n={int(g('EASING (base effect, MoM>0)', 'n_k0')) if pd.notna(g('EASING (base effect, MoM>0)', 'n_k0')) else 0}) versus "
            f"<b>{f(g('EASING (MoM<=0)', 'pct_cpi_up_k0'), 0)}%</b> after EASING with falling prices. "
            f"That is why base-effect EASING is called out separately."
        )
    commentary = summ.get("commentary")
    if commentary:
        pts.append(f"<b>Grounded commentary.</b> {commentary}")
    for p in pts:
        st.append(Paragraph(p, bul, bulletText="•"))

    st += [NextPageTemplate("land"), PageBreak()]

    def img(name, max_w, max_h):
        iw, ih = ImageReader(str(out_dir / name)).getSize()
        sc = min(max_w / iw, max_h / ih)
        return Image(str(out_dir / name), width=iw * sc, height=ih * sc)

    if (out_dir / "early_warning.png").exists():
        st.append(KeepTogether([
            Paragraph("2. Charts", h1), Spacer(1, 5), img("early_warning.png", 262 * mm, 138 * mm),
            Paragraph(
                f"Left: pressure score for all {cnt['scored']} scored commodities (hatched = EASING on base effect). Right: mandi YoY now ({mm_}, "
                f"{'month-to-date' if partial else 'closed'}) vs official CPI YoY ({cm_}). Unscored commodities are not charted.",
                small,
            ),
        ]))
        st.append(PageBreak())
        st.append(KeepTogether([
            Paragraph("Score drivers", h1), Spacer(1, 5), img("score_drivers.png", 250 * mm, 138 * mm),
            Paragraph(
                "The score has two parts: this month's mandi price move (blue) and how much wholesale YoY inflation has accelerated or slowed since the last CPI month (amber). "
                "When amber is strongly negative and blue is positive (rows marked *), the item is EASING only because last year's base was high.",
                small,
            ),
        ]))

    st += [NextPageTemplate("port"), PageBreak()]
    st.append(Paragraph("3. Signals by group", h1))

    def line(r):
        speed = r.speed_label.lower() if isinstance(getattr(r, "speed_label", None), str) else "speed unknown"
        parts = [
            f"<b>{r.commodity}</b>{tag(r)}: mandi {sgn(r.mandi_mom_pct, 1)}% MoM, {sgn(r.mandi_yoy_pct, 0)}% YoY; score <b>{sgn(r.pressure_score, 2)}</b>; "
            f"CPI weight {f(r.cpi_weight_pct, 2)}%; {speed}; "
            f"{nstates(r.n_states_mom)} ({f(r.coverage_pct, 0, suf='%')} of typical{', THIN' if r.coverage_flag == 'thin' else ''})."
        ]
        if isinstance(r.signal_note, str) and r.signal_note:
            parts.append(f"<font color='#B45309'><i>{r.signal_note}.</i></font>")
        return " ".join(parts)

    def sec(title, color, blurb, d):
        out = [Paragraph(f'<font color="{hexs(color)}"><b>{title}</b></font> ({len(d)}) - <font color="#555">{blurb}</font>', grp)]
        if d.empty:
            out.append(Paragraph("No commodities in this group this run.", bul, bulletText="•"))
        for r in d.itertuples():
            out.append(Paragraph(line(r), bul, bulletText="•"))
        return out

    st += sec("WARNING", RED, "mandi up 5%+ this month and YoY still accelerating", W_)
    st += sec("WATCH", ORG, "net upward pressure, below the warning trigger", WT)
    st += sec("EASING with falling or flat mandi prices", GRN, "genuine cooling", EP)
    st += sec("EASING on base effect", GRN, "YoY cooling outweighs a fresh MoM price rise; not clear relief", EB)
    tot = len(W_) + len(WT) + len(EP) + len(EB) + len(unscored)
    st.append(Paragraph(
        f"Group sizes {len(W_)} + {len(WT)} + {len(EP)} + {len(EB)}"
        + (f" + {len(unscored)} not scored" if len(unscored) else "")
        + f" = {tot} commodities. EASING total = {len(EP)} + {len(EB)} = {cnt['EASING']}.",
        small,
    ))
    if len(unscored):
        st.append(Paragraph(
            "<b>Not scored</b> (" + str(len(unscored)) + "): " + "; ".join(
                f"<b>{r.commodity}</b> ({nstates(r.n_states_mom)} with a matched MoM price, {nstates_count(r.n_states_yoy)} with a YoY price this run)"
                for r in unscored.itertuples()
            ) + ". Nothing is imputed: a commodity without a usable current-month price and prior-year price simply gets no score.",
            bul, bulletText="•",
        ))
    ag = (summ.get("sources") or {}).get("agmarknet", {})
    if ag.get("failed"):
        st.append(Paragraph(
            f"<b>Data-source note.</b> {ag['failed']} Agmarknet request(s) failed this run (e.g. rate limiting); the affected commodity-months are missing, not filled. "
            + "; ".join(str(e).split(": Failed")[0] for e in ag.get("errors", [])[:5]) + ".",
            bul, bulletText="•",
        ))

    st += [NextPageTemplate("land"), PageBreak()]
    st.append(Paragraph(f"4. Full data table - all {cnt['total']} commodities, sorted by pressure score (mandi {mm_}: {basis_txt})", h1))
    hdr = ["Commodity", "CPI wt<br/>%", "Mandi<br/>MoM %", "Mandi<br/>YoY %", "YoY accel<br/>pp", "Pressure<br/>score", "Signal", "Mandi<br/>basis",
           "States<br/>MoM / YoY", "Coverage<br/>vs typical", "Speed", "r same<br/>mo", "r next<br/>mo", "Dir. hit<br/>(same mo)", "Tracking"]
    hs = S("hs", fn="Helvetica-Bold", fontSize=6.8, leading=8.2, textColor=colors.white, alignment=1)
    rows = [[Paragraph(h, hs) for h in hdr]]
    cs = S("cs", fontSize=7.3, leading=9.0, alignment=1)
    csl = S("csl", fn="Helvetica-Bold", fontSize=7.5, leading=9.0)
    num = S("num", fontSize=7.3, leading=9.0, alignment=2)  # right-aligned tabular numbers
    for r in df.itertuples():
        sig = {"INSUFFICIENT DATA": "No data"}.get(r.signal, r.signal.title())
        if r.easing_but_rising:
            sig = "Easing*"
        elif r.watch_but_falling:
            sig = "Watch**"
        basis = "MTD" if r.mandi_is_partial else "Closed"
        cov = f"{f(r.coverage_pct, 0, suf='%')}{' (thin)' if r.coverage_flag == 'thin' else ''}"
        hit = f"{f(r.trail_hit_k0 * 100 if pd.notna(getattr(r, 'trail_hit_k0', np.nan)) else np.nan, 0, suf='%')} (n={nstates_count(getattr(r, 'trail_hit_n_k0', None))})" if pd.notna(getattr(r, "trail_hit_k0", np.nan)) else "n/a"
        spd = {"fast": "Fast (same month)", "slow": "Slow (next month)", "mixed": "Mixed", "weak": "Weak link"}.get(getattr(r, "speed_tag", None), "Unknown")
        trk = str(r.trail_link).title() if isinstance(getattr(r, "trail_link", None), str) and r.trail_link != "insufficient history" else "n/a"
        marks = ""
        if r.coverage_flag == "thin" and r.signal in ("WARNING", "WATCH"):
            marks += " †"
        if r.signal == "WARNING" and isinstance(getattr(r, "trail_link", None), str) and str(r.trail_link).lower() == "weak":
            marks += " ‡"
        rows.append([
            Paragraph(r.commodity + marks, csl),
            Paragraph(f(r.cpi_weight_pct, 2), num),
            Paragraph(f(r.mandi_mom_pct, 1, True), num),
            Paragraph(f(r.mandi_yoy_pct, 1, True), num),
            Paragraph(f(r.yoy_accel_pp, 1, True), num),
            Paragraph(f(r.pressure_score, 2, True), num),
            sig, basis, f"{nstates_count(r.n_states_mom)} / {nstates_count(r.n_states_yoy)}", cov,
            Paragraph(spd, cs),
            Paragraph(f(getattr(r, "trail_corr_k0", np.nan), 2), num),
            Paragraph(f(getattr(r, "trail_corr_k1", np.nan), 2), num),
            hit, trk,
        ])
    cw = [26, 13, 16, 16, 15, 16, 17, 14, 18, 20, 31, 13, 13, 23, 18]
    sc_ = (LW - 28 * mm) / sum(cw)
    t = Table(rows, colWidths=[x * sc_ for x in cw], repeatRows=1)
    ts = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("FONTSIZE", (0, 1), (-1, -1), 7.4),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ALIGN", (1, 1), (5, -1), "RIGHT"),
        ("ALIGN", (11, 1), (12, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, RULE),
        ("FONTNAME", (1, 1), (5, -1), "Helvetica"),
    ]
    for i, r in enumerate(df.itertuples(), 1):
        if i % 2 == 0:
            ts.append(("BACKGROUND", (0, i), (-1, i), LIGHT))
        ts += [("TEXTCOLOR", (6, i), (6, i), SC[r.signal]), ("FONTNAME", (6, i), (6, i), "Helvetica-Bold")]
        if r.coverage_flag == "thin":
            ts.append(("TEXTCOLOR", (9, i), (9, i), AMBER))
        if r.mandi_is_partial:
            ts.append(("TEXTCOLOR", (7, i), (7, i), AMBER))
    t.setStyle(TableStyle(ts))
    st.append(t)
    st.append(Paragraph(
        f"<b>Counts in this table:</b> Warning {int((df.signal == 'WARNING').sum())}, Watch {int((df.signal == 'WATCH').sum())}, Easing {int((df.signal == 'EASING').sum())} "
        f"(of which {int(df.easing_but_rising.sum())} marked * = base effect, mandi MoM positive), No data {int((df.signal == 'INSUFFICIENT DATA').sum())}; total {len(df)}. "
        "** = WATCH driven by YoY acceleration while mandi MoM did not rise. † = WARNING/WATCH resting on thin state coverage. ‡ = WARNING with weak trailing tracking (same-month r below 0.4). MTD = month-to-date (partial). "
        "Coverage = states reporting now / median states over the last 12 closed months; thin = under 5 states or under 60% of typical. "
        f"Trailing columns use the {hist.get('window_months', 36)} CPI months to {cm_} (window {hist.get('trailing_window', 'n/a')}), only with 24+ observations: "
        "r same mo = correlation of mandi MoM with CPI MoM in the same month (the next print); r next mo = with CPI MoM one month later; "
        "Dir. hit = share of past signals (up = Warning/Watch, down = Easing) whose direction matched the CPI MoM sign in the same month. n/a = not computable from real data.",
        small,
    ))

    st += [NextPageTemplate("port"), PageBreak()]
    st.append(Paragraph("5. How to read this, and what the backtest says", h1))
    meth = [
        "<b>Pressure score.</b> CPI weight x (0.5 x mandi MoM % + 0.5 x YoY acceleration), where YoY acceleration = wholesale YoY now minus wholesale YoY in the last CPI month. "
        "It ranks items; it is not a forecast of CPI points.",
        "<b>Signals.</b> <font color='#B42318'><b>WARNING</b></font>: mandi up 5%+ this month and YoY accelerating. <font color='#B45309'><b>WATCH</b></font>: score above zero. "
        "<font color='#1F7A4D'><b>EASING</b></font>: score zero or below. <b>Base effect:</b> the YoY term can pull the score negative even though the mandi price rose this month "
        "(it is cooling versus a high year-ago base). We keep the label EASING (so counts and the WARNING tracking are unchanged) and mark those rows <b>EASING (base effect)</b> with the note and MoM shown.",
        "<b>Confidence tiers are retired.</b> The old High/Medium/Low tag came from ~7 months of data and did not validate: in the backtest all three tiers hit about 64%. "
        "It is replaced by measured numbers on a <b>trailing 36-month window (24 minimum)</b>: same-month and next-month correlation of mandi MoM with CPI MoM, "
        "and the direction hit rate of past signals. The 'Tracking' column simply bins the same-month r (strong >= 0.7, moderate 0.4 to 0.7, weak below 0.4).",
        "<b>Speed tags</b> (how fast CPI follows mandi), from all closed history to date (about " + str(int(df.speed_n.max()) if "speed_n" in df.columns and df.speed_n.notna().any() else 0) + " months): <b>Fast (same month)</b> if same-month r exceeds next-month r by 0.15 or more; "
        "<b>Slow (next month)</b> if next-month r exceeds same-month r by 0.15 or more; <b>Mixed</b> if within 0.15; <b>Weak link</b> if both r are below 0.35 (mandi barely explains CPI for that item). "
        "Thresholds were fixed before the tags were computed. Standard error on each r is about 0.1, so gaps under 0.2 are only suggestive.",
        "<b>Coverage.</b> Mandi prices are an unweighted average over reporting states, matched between months. Few reporting states (see Coverage) means a noisier number.",
        "<b>Month-to-date.</b> " + (f"The {mm_} figures are partial-month. Early-month averages can swing as more markets report, so MoM can change materially by month-end." if partial else "The mandi month is closed."),
        "<b>Honest limits.</b> No guaranteed one-month lead. The edge is that mandi data arrives before the CPI print. WARNING is the strongest signal; EASING is the weakest, "
        "and base-effect EASING behaved more like WATCH in the replay. The national mandi figure is not weighted by arrivals or state CPI weights. "
        "Wheat atta cannot be scored (1 reporting state, no prior-year price) and its pre-2026 CPI series is shared with wheat, so it is excluded from all trailing metrics.",
    ]
    mt = Table([[[Paragraph(p, bul, bulletText="•") for p in meth]]], colWidths=[W])
    mt.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.7, NAVY),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FBFAF7")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    st.append(mt)

    if len(ctx):
        st.append(Paragraph("Historical CPI outcome after each signal type", h1))
        hdr = ["Signal group", "Signals (n)", "CPI rose, same-month print", "Median CPI MoM, same month", "CPI rose, month after", "Median CPI MoM, month after"]
        hh = S("hh", fn="Helvetica-Bold", fontSize=7.6, leading=9.3, textColor=colors.white, alignment=1)
        order = ["WARNING", "WATCH", "EASING (MoM<=0)", "EASING (base effect, MoM>0)"]
        rr = [[Paragraph(h, hh) for h in hdr]]
        c = ctx.set_index("group")
        for gname in order:
            if gname in c.index:
                x = c.loc[gname]
                rr.append([
                    gname.replace("MoM<=0", "prices falling/flat").replace("MoM>0", "prices rising"),
                    f"{int(x.n_signals)}",
                    f"{f(x.pct_cpi_up_k0, 0)}% (n={int(x.n_k0)})",
                    f(x.median_cpi_mom_k0, 2, True) + "%",
                    f"{f(x.pct_cpi_up_k1, 0)}% (n={int(x.n_k1)})",
                    f(x.median_cpi_mom_k1, 2, True) + "%",
                ])
        ht = Table(rr, colWidths=[W * x for x in [.27, .11, .20, .15, .15, .12]], repeatRows=1)
        ht.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("FONTSIZE", (0, 1), (-1, -1), 8.0),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 3.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ]))
        st += [ht, Paragraph(
            f"Replay of this tool's own signals on closed months {hist.get('first_month', '?')} to {hist.get('last_month', '?')} against item-level CPI MoM (zero moves excluded; "
            "Wheat atta excluded). Overlapping, cross-commodity observations are not independent, so treat percentages as descriptive. "
            "'Same-month print' is the CPI release for the same month as the mandi signal, i.e. the next release.",
            small,
        )]

    if commercial:
        st += [NextPageTemplate("port"), PageBreak()]
        st.append(Paragraph("6. Sources and licences", h1))
        src_intro = S("src", fontSize=8.0, leading=10.6, textColor=colors.HexColor("#222"), spaceAfter=2)
        src_bul = S("srcb", fontSize=7.8, leading=10.4, textColor=colors.HexColor("#222"), leftIndent=12, bulletIndent=2, spaceAfter=2)
        st.append(Paragraph(
            "All figures are computed from live official or officially published sources fetched at run time. "
            "Missing values are shown as n/a and are never filled or imputed.", src_intro))
        sources = [
            "<b>Agmarknet wholesale (mandi) prices.</b> Directorate of Marketing &amp; Inspection (DMI), Ministry of Agriculture "
            "&amp; Farmers Welfare, Government of India. Monthly state-wise wholesale prices used for the signals come from the "
            "public Agmarknet Price Trend API: https://api.agmarknet.gov.in/v1/price-trend/wholesale-prices-monthly "
            "(portal: https://agmarknet.gov.in).",
            "<b>data.gov.in daily mandi resource</b> (freshness check only). &quot;Current Daily Price of Various Commodities from "
            "Various Markets (Mandi)&quot;, https://data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070. Licensed under the "
            "Government Open Data License – India (GODL-India): https://data.gov.in/government-open-data-license-india.",
            "<b>MoSPI Consumer Price Index and item weights.</b> Ministry of Statistics and Programme Implementation, Government "
            "of India. Item-level CPI (base 2024=100) from the MoSPI CPI API: https://api.mospi.gov.in/api/cpi/getCPIData. "
            "Official item weights from the MoSPI Expert Group report, Annexure 5.3. This is Category A open-access data. "
            "Copyright / reuse policy: https://www.mospi.gov.in/CopyrightPolicy.",
            "<b>World Bank Climate Change Knowledge Portal (rainfall context only).</b> ERA5 India-mean monthly precipitation "
            "from the CCKP API. Licensed under Creative Commons Attribution 4.0 International (CC BY 4.0): "
            "https://climateknowledgeportal.worldbank.org/metadata and https://creativecommons.org/licenses/by/4.0/.",
        ]
        for s in sources:
            st.append(Paragraph(s, src_bul, bulletText="•"))
        notice = Table([[Paragraph(
            "<b>Notice.</b> Figures in this report are adapted or derived from official data; they are not official statistics. "
            "This report does not imply endorsement by MoSPI, DMI, the Ministry of Agriculture &amp; Farmers Welfare, "
            "the Government of India, or the World Bank.",
            S("nt", fontSize=8.0, leading=10.8, textColor=colors.HexColor("#1F2937")))]], colWidths=[W])
        notice.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
            ("BOX", (0, 0), (-1, -1), 0.6, NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        st += [Spacer(1, 6), notice]

    doc.build(st)
    return cnt
