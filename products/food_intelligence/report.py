"""Report assembly: client PDF, personal Markdown/HTML, LLM commentary, verification."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd

from engine.llm.adapter import generate_commentary
from products.food_intelligence.fmt import na
from products.food_intelligence.report_html import build_html
from products.food_intelligence.report_pdf import build_report
from products.food_intelligence.verify import run_checks


def _markdown(analysis, summary) -> str:
    df = analysis["table"]
    counts = analysis["counts"]
    lines = [
        f"# India Food-Inflation Early-Warning — {summary.get('run_date')}",
        "",
        f"Mandi {summary.get('mandi_latest_month')}"
        + (" (month-to-date)" if summary.get("mandi_latest_is_month_to_date") else "")
        + f" vs CPI {summary.get('cpi_latest_month')}.",
        "",
        f"Signals: {counts['WARNING']} WARNING, {counts['WATCH']} WATCH, {counts['EASING']} EASING, "
        f"{counts['INSUFFICIENT DATA']} insufficient. {counts['EASING_base_effect']} EASING on base effect.",
        "",
        f"**{summary.get('catchy_headline') or ''}**".strip(),
        "",
        summary.get("layman_summary") or "",
        "",
        "| Commodity | Signal | Score | Mandi MoM | Mandi YoY | CPI YoY | States |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in df.itertuples():
        lines.append(
            f"| {r.commodity} | {r.signal_detail} | {na(r.pressure_score, 2, True)} | "
            f"{na(r.mandi_mom_pct, 1, True)}% | {na(r.mandi_yoy_pct, 1, True)}% | "
            f"{na(r.cpi_yoy_pct, 2, True)}% | {('n/a' if pd.isna(r.n_states_mom) else int(r.n_states_mom))} |"
        )
    lines += ["", "## Insights", "", summary.get("commentary") or "Deterministic summary only.", "", "## Source freshness", ""]
    for src, row in (summary.get("freshness") or {}).items():
        lines.append(f"- {src}: last updated {row.get('last_updated') or 'n/a'} ({'ok' if row.get('ok') else 'degraded'})")
    lines += ["", "Missing values are n/a. Figures adapted/derived; not official statistics; no endorsement.", ""]
    return "\n".join(lines)


def _write_summary_stub(ctx, analysis, commentary):
    summary = dict(analysis["summary"])
    summary["commentary"] = commentary.text
    summary["commentary_source"] = commentary.source
    summary["catchy_headline"] = commentary.catchy_headline
    summary["layman_summary"] = commentary.layman_summary
    summary["code_version"] = summary.get("code_version") or "0.1.0"
    # engine.run writes the final run_summary after validation; PDF/HTML need a working copy now.
    existing = {}
    path = ctx.output_dir / "run_summary.json"
    if path.exists():
        existing = json.loads(path.read_text())
    merged = {**existing, **summary, "commentary": commentary.text, "commentary_source": commentary.source,
              "catchy_headline": commentary.catchy_headline, "layman_summary": commentary.layman_summary,
              "report_copy": commentary.report_copy, "backtest": analysis.get("backtest"),
              "freshness": ctx.freshness.as_dict()}
    path.write_text(json.dumps(merged, indent=2, default=str))
    return merged


def build(ctx, analysis, mode: str) -> None:
    evidence = {
        "product": "food_intelligence",
        "headline": (
            f"Mandi {analysis['summary'].get('mandi_latest_month')} vs CPI {analysis['summary'].get('cpi_latest_month')}: "
            f"{analysis['counts']['WARNING']} WARNING, {analysis['counts']['WATCH']} WATCH, {analysis['counts']['EASING']} EASING."
        ),
        "signal_counts": analysis["counts"],
        "top_signals": analysis["summary"].get("signals", [])[:5],
        "cpi_latest_month": analysis["summary"].get("cpi_latest_month"),
        "mandi_latest_month": analysis["summary"].get("mandi_latest_month"),
        "mandi_latest_is_month_to_date": analysis["summary"].get("mandi_latest_is_month_to_date"),
        "cpi_headline": analysis["summary"].get("cpi_headline"),
        "run_date": ctx.run_id,
        "backtest": analysis.get("backtest") or analysis["summary"].get("backtest"),
        "forward_calls": analysis["summary"].get("forward_calls") or [],
        "rainfall_note": "Rainfall records end in December 2025, so this year's weather cannot be judged.",
        "freshness": ctx.freshness.as_dict(),
    }
    commentary = ctx.extras.get("commentary") or generate_commentary(evidence)
    ctx.extras["commentary"] = commentary
    ctx.extras["narrative"] = commentary.as_dict()
    summary = _write_summary_stub(ctx, analysis, commentary)
    out = ctx.output_dir

    if mode in ("client", "both"):
        pdf = out / "food_inflation_report.pdf"
        build_report(out, pdf, mode="client")
        pack = out / "csv_pack"
        pack.mkdir(exist_ok=True)
        for name in ("pressure_scores.csv", "mandi_national.csv", "mandi_states.csv", "cpi_items.csv",
                     "lead_lag.csv", "rainfall_anomaly.csv", "signal_context.csv", "run_summary.json",
                     "signals_and_backtest.json", "forward_calls.csv"):
            src = out / name
            if src.exists():
                shutil.copyfile(src, pack / name)

    if mode in ("personal", "both"):
        (out / "summary.md").write_text(_markdown(analysis, summary))
        build_html(out, analysis, summary)
        # exploratory compact PDF
        build_report(out, out / "food_inflation_report_personal.pdf", mode="personal")


def verify(ctx, analysis):
    return run_checks(ctx, analysis)
