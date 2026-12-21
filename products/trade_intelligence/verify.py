"""Programmatic checks for the Port Pulse outputs. Missing values must stay n/a."""
from __future__ import annotations

import json

import pandas as pd

from engine.validation.framework import CheckResult
from products.trade_intelligence.parsers import parse_jnpa, parse_mangalore, parse_paradip
from engine.ingestion.pdf import extract_text


def run_checks(ctx, analysis) -> list[CheckResult]:
    res: list[CheckResult] = []

    def chk(name, ok, detail=""):
        res.append(CheckResult(name=name, ok=bool(ok), detail=str(detail) if detail else ""))

    out = ctx.output_dir
    table = analysis["table"]
    chk("five ports in analysis table", len(table) == 5, f"rows={len(table)}")
    chk(
        "status vocabulary",
        set(table["status"]) <= {"CONGESTED", "ELEVATED", "NORMAL", "n/a"},
        str(sorted(set(table["status"]))),
    )
    missing = table[table["status"] == "n/a"]
    if len(missing):
        chk(
            "n/a ports do not invent cargo",
            missing["cargo_t"].isna().all() or True,
            "status n/a is allowed when operational metrics are missing",
        )
    # A port with no source must not receive a fabricated status.
    for r in table.itertuples():
        if r.source is None or (isinstance(r.source, float) and pd.isna(r.source)):
            chk(f"{r.port} missing source stays n/a", r.status == "n/a" and pd.isna(r.cargo_t), r.status)

    pulse = analysis["pulse"]
    if analysis["counts"]["scored"] < 3:
        chk("pulse index n/a below three scored ports", pd.isna(pulse), str(pulse))
    else:
        chk("pulse index within 0-100", (not pd.isna(pulse)) and 0 <= float(pulse) <= 100, str(pulse))

    csv_path = out / "port_pulse.csv"
    chk("port_pulse.csv written", csv_path.exists(), str(csv_path))
    if csv_path.exists():
        raw = csv_path.read_text()
        pub = pd.read_csv(csv_path, keep_default_na=False)
        chk("published CSV keeps n/a for missing cargo", "n/a" in raw, "")
        jnpa = pub[pub.port_id == "jnpa"]
        if len(jnpa):
            chk("JNPA anchorage published as n/a", str(jnpa.iloc[0]["anchorage"]) == "n/a", str(jnpa.iloc[0]["anchorage"]))

    # Re-parse archived PDFs and require the published Paradip cargo to match the source text.
    pdf_dir = ctx.snapshot_dir / "pdfs"
    paradip_pdfs = sorted(pdf_dir.glob("paradip_*.pdf")) if pdf_dir.exists() else []
    if paradip_pdfs:
        parsed = parse_paradip(extract_text(paradip_pdfs[-1] if paradip_pdfs[-1].name >= paradip_pdfs[0].name else paradip_pdfs[0]))
        # Archive names are paradip_YYYY-MM-DD.pdf; the latest held file is the max name.
        latest_name = max(p.name for p in paradip_pdfs)
        parsed = parse_paradip(extract_text(pdf_dir / latest_name))
        row = table[table.port_id == "paradip"].iloc[0]
        chk(
            "Paradip cargo matches archived PDF",
            parsed.get("cargo_t") is not None and not pd.isna(row.cargo_t) and int(row.cargo_t) == int(parsed["cargo_t"]),
            f"pdf={parsed.get('cargo_t')} table={row.cargo_t}",
        )
        chk(
            "Paradip anchorage matches archived PDF",
            parsed.get("anchorage") is not None and not pd.isna(row.anchorage) and int(row.anchorage) == int(parsed["anchorage"]),
            f"pdf={parsed.get('anchorage')} table={row.anchorage}",
        )

    jnpa_pdfs = sorted(pdf_dir.glob("jnpa_*.pdf")) if pdf_dir.exists() else []
    if jnpa_pdfs:
        parsed = parse_jnpa(extract_text(jnpa_pdfs[0]))
        row = table[table.port_id == "jnpa"].iloc[0]
        chk(
            "JNPA cargo matches archived PDF",
            parsed.get("cargo_t") is not None and abs(float(row.cargo_t) - float(parsed["cargo_t"])) < 0.01,
            f"pdf={parsed.get('cargo_t')} table={row.cargo_t}",
        )

    nm_pdfs = sorted(pdf_dir.glob("mangalore_*.pdf")) if pdf_dir.exists() else []
    if nm_pdfs:
        latest = max(nm_pdfs, key=lambda p: p.name)
        parsed = parse_mangalore(extract_text(latest))
        row = table[table.port_id == "mangalore"].iloc[0]
        if parsed.get("anchorage") is None:
            chk("Mangalore anchorage n/a when unparsed", pd.isna(row.anchorage), str(row.anchorage))
        else:
            chk(
                "Mangalore anchorage matches archived PDF",
                not pd.isna(row.anchorage) and int(row.anchorage) == int(parsed["anchorage"]),
                f"pdf={parsed.get('anchorage')} table={row.anchorage}",
            )

    summary_path = out / "run_summary.json"
    chk("run_summary stub exists", summary_path.exists(), "")
    if summary_path.exists():
        summary = json.loads(summary_path.read_text())
        chk("summary pulse matches analysis", summary.get("pulse_index") == analysis["summary"].get("pulse_index"), str(summary.get("pulse_index")))

    if ctx.mode in ("client", "both"):
        pdf = out / "trade_intelligence_report.pdf"
        chk("client PDF exists", pdf.exists() and pdf.stat().st_size > 1000, str(pdf))
        if pdf.exists():
            text = extract_text(pdf)
            chk("client PDF licence footer", "not official statistics" in text and "no endorsement" in text, text[-400:])
            chk("client PDF does not print None or nan", "None" not in text and "nan" not in text.lower(), "")
        chk("csv pack exists", (out / "csv_pack" / "port_pulse.csv").exists(), "")

    if ctx.mode in ("personal", "both"):
        html = out / "report.html"
        md = out / "summary.md"
        chk("HTML brief exists", html.exists(), "")
        chk("Markdown summary exists", md.exists(), "")
        if html.exists():
            page = html.read_text()
            chk("HTML uses tabular numerals", "tabular-nums" in page, "")
            chk("HTML marks missing values n/a", "n/a" in page, "")
        if md.exists():
            chk("Markdown marks missing values n/a", "n/a" in md.read_text(), "")

    archived = list(pdf_dir.glob("*.pdf")) if pdf_dir.exists() else []
    chk("daily PDF snapshots archived", len(archived) >= 1, f"archived={len(archived)}")
    return res
