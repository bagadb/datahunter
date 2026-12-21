"""Institutional client PDF for India Port & Trade Pulse."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate, Frame, Image, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from products.trade_intelligence.fmt import na, num

NAVY = colors.HexColor("#0F1C2E")
INK = colors.HexColor("#1A1A1A")
GREY = colors.HexColor("#5C6570")
RULE = colors.HexColor("#E4E0D8")
PAPER = colors.HexColor("#F7F5F1")
RED = colors.HexColor("#B42318")
AMBER = colors.HexColor("#B45309")
GREEN = colors.HexColor("#1F7A4D")

FOOTER = (
    "<b>Figures adapted/derived from official port and ministry publications; "
    "not official statistics; no endorsement</b> by the port authorities, the Ministry of Coal, "
    "the Ministry of Steel, Grid-India or the Government of India. "
    "Missing ports and metrics are n/a and are never filled."
)


def S(name, **k):
    return ParagraphStyle(name, fontName=k.pop("fn", "Helvetica"), **k)


def xml(text) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _status_color(status: str):
    return {"CONGESTED": RED, "ELEVATED": AMBER, "NORMAL": GREEN}.get(status, GREY)


def build_report(out_dir, pdf_path, mode="client"):
    out_dir = Path(out_dir)
    df = pd.read_csv(out_dir / "port_pulse.csv", keep_default_na=False)
    summ = json.loads((out_dir / "run_summary.json").read_text())
    commercial = mode == "client"
    rdate = datetime.strptime(summ["run_date"], "%Y-%m-%d")
    dstr = f"{rdate.day} {rdate:%b %Y}"
    version = summ.get("code_version") or "0.1.0"
    counts = summ.get("counts") or {}
    pulse = summ.get("pulse_index")
    pulse_txt = "n/a" if pulse is None else f"{float(pulse):.1f}"

    def header_footer(c, doc):
        c.saveState()
        w, h = c._pagesize
        if doc.page > 1:
            c.setFillColor(NAVY)
            c.rect(0, h - 12 * mm, w, 12 * mm, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(16 * mm, h - 7.6 * mm, "India Port & Trade Pulse")
            c.setFont("Helvetica", 8)
            c.drawRightString(w - 16 * mm, h - 7.6 * mm, f"{dstr}  |  v{version}")
        foot_y = 18 * mm if commercial else 12 * mm
        c.setStrokeColor(RULE)
        c.line(16 * mm, foot_y, w - 16 * mm, foot_y)
        c.setFillColor(GREY)
        c.setFont("Helvetica", 7)
        c.drawString(16 * mm, foot_y - 4 * mm, "Data Hunter  ·  missing = n/a")
        c.drawRightString(w - 16 * mm, foot_y - 4 * mm, f"Page {doc.page}")
        if commercial:
            ft = ParagraphStyle("ft", fontName="Helvetica", fontSize=6.1, leading=7.4, textColor=GREY)
            para = Paragraph(FOOTER, ft)
            para.wrap(w - 32 * mm, 12 * mm)
            para.drawOn(c, 16 * mm, 4.2 * mm)
        c.restoreState()

    bottom = 24 * mm if commercial else 16 * mm
    doc = BaseDocTemplate(
        str(pdf_path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=16 * mm, bottomMargin=bottom,
        title="India Port & Trade Pulse", author="Data Hunter",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="port", frames=[frame], onPage=header_footer, pagesize=A4)])

    h1 = S("h1", fn="Helvetica-Bold", fontSize=13, leading=16, textColor=NAVY, spaceBefore=8, spaceAfter=6)
    body = S("body", fontSize=9, leading=12.2, textColor=INK, spaceAfter=6)
    small = S("small", fontSize=8, leading=10.4, textColor=GREY, spaceAfter=4)
    story = []

    banner = Table([[Paragraph(
        '<font color="#C9B89A" size="8">DATA HUNTER  ·  INSTITUTIONAL RESEARCH NOTE</font><br/><br/>'
        '<font color="white" size="18"><b>India Port &amp; Trade Pulse</b></font><br/><br/>'
        f'<font color="#E6E0D4" size="9">{dstr}  ·  Prepared by Data Hunter  ·  v{version}</font>',
        S("ban", fontSize=9, leading=12, textColor=colors.white),
    )]], colWidths=[doc.width])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 14),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
    ]))
    story.append(banner)
    story.append(Spacer(1, 8))

    headline = xml(summ.get("catchy_headline") or "")
    layman = xml(summ.get("layman_summary") or "")
    if headline or layman:
        meaning = Table([[Paragraph(
            '<font color="#5C6570" size="8">WHAT THIS ACTUALLY MEANS</font><br/><br/>'
            f'<font color="#0F1C2E" size="13"><b>{headline}</b></font><br/><br/>'
            f'<font color="#2B3138" size="9">{layman}</font>',
            S("meaning", fontSize=9, leading=12.4),
        )]], colWidths=[doc.width])
        meaning.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FBFAF7")),
            ("BOX", (0, 0), (-1, -1), 0.5, RULE),
            ("LINEBEFORE", (0, 0), (0, -1), 3, NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(meaning)
        story.append(Spacer(1, 8))

    copy = summ.get("report_copy") or {}
    backtest = summ.get("backtest") or {}
    calls = ((backtest.get("today") or {}).get("calls") or [])
    if calls:
        story.append(Paragraph("What's likely to happen next", h1))
        story.append(Paragraph(xml(copy.get("layer1_whats_coming") or summ.get("layman_summary") or ""), body))
        call_data = [["Port", "Call", "Leading signal", "Past hit rate"]]
        for row in calls:
            hit = row.get("hit_rate_pct")
            n = row.get("calls_tested")
            hit_txt = "n/a" if hit is None else f"{hit}% (n={n})"
            call_data.append([
                str(row.get("port") or ""),
                str(row.get("call") or ""),
                str(row.get("leading_signal") or "n/a"),
                hit_txt,
            ])
        ct = Table(call_data, colWidths=[28*mm, 42*mm, 70*mm, 28*mm])
        ct.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.2),
            ("GRID", (0, 0), (-1, -1), 0.3, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(ct)
        story.append(Spacer(1, 8))
        layer2 = copy.get("layer2_why_and_business") or {}
        layer3 = copy.get("layer3_track_record") or {}
        overall = backtest.get("overall") or {}
        span = backtest.get("backtest_span") or {}
        story.append(Paragraph("The leading trends behind these calls", h1))
        story.append(Paragraph(xml(layer2.get("why") or ""), body))
        story.append(Paragraph(xml(layer2.get("business") or ""), body))
        story.append(Paragraph("If this process ran in the past, would it have been right?", h1))
        story.append(Paragraph(xml(layer3.get("summary") or ""), body))
        story.append(Paragraph(xml(layer3.get("examples") or ""), body))
        story.append(Paragraph(xml(layer3.get("limits") or ""), body))
        story.append(Paragraph(
            f"Real window {span.get('first_date') or 'n/a'} to {span.get('last_date') or 'n/a'}: "
            f"{overall.get('correct') if overall.get('correct') is not None else 'n/a'} of {overall.get('calls') if overall.get('calls') is not None else 'n/a'} scored calls right "
            f"({overall.get('hit_rate_pct') if overall.get('hit_rate_pct') is not None else 'n/a'}%).",
            small,
        ))

    label = S("kpi-label", fontSize=7.4, leading=9, textColor=GREY)
    value = S("kpi-value", fn="Helvetica-Bold", fontSize=16, leading=19, textColor=NAVY)
    value_red = S("kpi-red", fn="Helvetica-Bold", fontSize=16, leading=19, textColor=RED)
    value_amber = S("kpi-amber", fn="Helvetica-Bold", fontSize=16, leading=19, textColor=AMBER)
    kpis = [
        [
            Paragraph("PULSE INDEX", label),
            Paragraph("CONGESTED", label),
            Paragraph("ELEVATED", label),
            Paragraph("NORMAL / N/A", label),
        ],
        [
            Paragraph(pulse_txt, value),
            Paragraph(str(counts.get("CONGESTED", 0)), value_red),
            Paragraph(str(counts.get("ELEVATED", 0)), value_amber),
            Paragraph(f"{counts.get('NORMAL', 0)} / {counts.get('n/a', 0)}", value),
        ],
    ]
    kpi_table = Table(kpis, colWidths=[doc.width / 4.0] * 4)
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PAPER),
        ("BOX", (0, 0), (-1, -1), 0.4, RULE),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
        ("TOPPADDING", (0, 1), (-1, 1), 1),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(kpi_table)
    story.append(Spacer(1, 8))
    story.append(Paragraph(summ.get("commentary") or "Deterministic port snapshot.", body))

    story.append(Paragraph("Port board", h1))
    header = ["Port", "Date", "Status", "Cargo t", "Vs base", "Anchor", "Berth", "Occ."]
    data = [header]
    for r in df.itertuples():
        def shown(value, kind="raw"):
            text = str(value)
            if text in {"", "n/a", "nan", "None"}:
                return "n/a"
            if kind == "cargo":
                return f"{float(text):,.0f}"
            if kind == "pct":
                return f"{float(text):+.1f}%"
            if kind == "occ":
                return f"{float(text):.0f}%"
            if kind == "int":
                return f"{float(text):.0f}"
            return text

        data.append([
            str(r.port),
            shown(r.obs_date),
            shown(r.status),
            shown(r.cargo_t, "cargo"),
            shown(r.cargo_vs_baseline_pct, "pct"),
            shown(r.anchorage, "int"),
            shown(r.berthed, "int"),
            shown(r.occupancy_pct, "occ"),
        ])
    table = Table(data, colWidths=[28*mm, 22*mm, 24*mm, 24*mm, 20*mm, 18*mm, 16*mm, 16*mm])
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.4),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.3, RULE),
        ("BACKGROUND", (0, 1), (-1, -1), colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for i, r in enumerate(df.itertuples(), start=1):
        style_cmds.append(("TEXTCOLOR", (2, i), (2, i), _status_color(str(r.status))))
        style_cmds.append(("FONTNAME", (2, i), (2, i), "Helvetica-Bold"))
    table.setStyle(TableStyle(style_cmds))
    story.append(table)
    story.append(Paragraph(
        "Cargo versus baseline compares the latest print with the mean of earlier archived days in this run. "
        "JNPA anchorage is n/a because the daily status sheet does not publish a queue count.",
        small,
    ))

    cargo_png = out_dir / "cargo_throughput.png"
    anch_png = out_dir / "anchorage_queue.png"
    if cargo_png.exists():
        story.append(Image(str(cargo_png), width=doc.width, height=doc.width * 0.46))
    if anch_png.exists():
        story.append(Spacer(1, 4))
        story.append(Image(str(anch_png), width=doc.width, height=doc.width * 0.46))

    story.append(PageBreak())
    story.append(Paragraph("Method and context", h1))
    story.append(Paragraph(
        "CONGESTED: anchorage of at least 8 vessels, or occupancy of at least 90%. "
        "ELEVATED: anchorage of at least 4, occupancy of at least 75%, or cargo at least 15% below the prior baseline. "
        "NORMAL requires at least one operational metric. A port with no usable print is n/a. "
        "The pulse index is the mean of scored port readings and is published only when at least three ports are scored. "
        "New Mangalore cargo is summed from printed DAY quantities and stays n/a when a working row does not print a readable day total. "
        "Daily PDFs are archived by run date because the ports overwrite the same filenames.",
        body,
    ))
    ctx = summ.get("context") or {}
    story.append(Paragraph(
        f"Coal monthly statistics: {ctx.get('coal_month') or 'n/a'}. "
        f"Steel monthly summary: {ctx.get('steel_month') or 'n/a'}. "
        f"Grid-India daily PSP file: {ctx.get('grid_file') or 'n/a'}.",
        body,
    ))
    story.append(Paragraph("Sources and licences", h1))
    story.append(Paragraph(
        "Paradip Port Authority daily traffic report (DH-0874). Jawaharlal Nehru Port Authority daily performance report (DH-0872). "
        "New Mangalore Port Authority daily vessel position (DH-2176). Chennai Port Authority vessel reports (DH-1591). "
        "Deendayal Port Authority berthing status (DH-1567). Ministry of Coal monthly statistics (DH-1592). "
        "Ministry of Steel monthly summary (DH-1593). Grid-India daily PSP listing (DH-1443). "
        "Relationships RL-0083, RL-0065 and RL-0035 describe the combined port-and-trade view.",
        body,
    ))
    story.append(Paragraph(
        "Figures adapted/derived; not official statistics; no endorsement. "
        "This note is not an official statistic of any port authority or ministry.",
        small,
    ))
    doc.build(story)
    return Path(pdf_path)
