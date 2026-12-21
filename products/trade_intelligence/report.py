"""Report assembly for India Port & Trade Pulse."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from engine.analytics.helpers import json_safe
from engine.llm.adapter import generate_commentary
from products.trade_intelligence.chart import make_charts
from products.trade_intelligence.fmt import na, num
from products.trade_intelligence.report_html import build_html
from products.trade_intelligence.report_pdf import build_report
from products.trade_intelligence.verify import run_checks


def _markdown(analysis, summary) -> str:
    df = analysis["table"]
    counts = analysis["counts"]
    pulse = analysis["pulse"]
    lines = [
        f"# India Port & Trade Pulse — {summary.get('run_date')}",
        "",
        f"Pulse index: {na(pulse, 1)}. Ports scored: {counts['scored']} of {counts['ports']}. "
        f"{counts['CONGESTED']} CONGESTED, {counts['ELEVATED']} ELEVATED, {counts['NORMAL']} NORMAL, {counts['n/a']} n/a.",
        "",
        f"**{summary.get('catchy_headline') or ''}**".strip(),
        "",
        summary.get("layman_summary") or "",
        "",
        "| Port | Date | Status | Cargo t | vs baseline | Anchorage | Berthed | Occupancy |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in df.itertuples():
        lines.append(
            f"| {r.port} | {r.obs_date or 'n/a'} | {r.status} | {num(r.cargo_t)} | "
            f"{na(r.cargo_vs_baseline_pct, 1, True)}% | {num(r.anchorage)} | {num(r.berthed)} | "
            f"{na(r.occupancy_pct, 1)}% |"
        )
    ctx = analysis["context"]
    lines += [
        "",
        "## Context",
        "",
        f"- Coal monthly statistics: {ctx.get('coal_month') or 'n/a'}",
        f"- Steel monthly summary: {ctx.get('steel_month') or 'n/a'}",
        f"- Grid-India daily PSP file: {ctx.get('grid_file') or 'n/a'}",
        "",
        "## Insights",
        "",
        summary.get("commentary") or "Deterministic summary only.",
        "",
        "Missing ports and metrics are n/a. Figures adapted/derived; not official statistics; no endorsement.",
        "",
    ]
    return "\n".join(lines)


def _write_summary_stub(ctx, analysis, commentary):
    summary = dict(analysis["summary"])
    summary["commentary"] = commentary.text
    summary["commentary_source"] = commentary.source
    summary["catchy_headline"] = commentary.catchy_headline
    summary["layman_summary"] = commentary.layman_summary
    summary["run_date"] = ctx.run_id
    summary["freshness"] = ctx.freshness.as_dict()
    path = ctx.output_dir / "run_summary.json"
    existing = json.loads(path.read_text()) if path.exists() else {}
    merged = {**summary, **existing, "commentary": commentary.text, "commentary_source": commentary.source,
              "catchy_headline": commentary.catchy_headline, "layman_summary": commentary.layman_summary,
              "report_copy": commentary.report_copy, "backtest": analysis.get("backtest"),
              "freshness": ctx.freshness.as_dict(), "run_date": ctx.run_id}
    path.write_text(json.dumps(json_safe(merged), indent=2))
    return merged


def build(ctx, analysis, mode: str) -> None:
    make_charts(ctx.output_dir, analysis["table"])
    counts = analysis["counts"]
    evidence = {
        "product": "trade_intelligence",
        "headline": (
            f"Port Pulse {analysis['summary'].get('pulse_index') if analysis['summary'].get('pulse_index') is not None else 'n/a'}: "
            f"{counts['CONGESTED']} CONGESTED, {counts['ELEVATED']} ELEVATED, {counts['NORMAL']} NORMAL, {counts['n/a']} n/a."
        ),
        "pulse_index": analysis["summary"].get("pulse_index"),
        "counts": counts,
        "ports": [
            {"port": r["port"], "status": r["status"], "cargo_t": r["cargo_t"], "anchorage": r["anchorage"]}
            for r in analysis["summary"]["ports"]
        ],
        "run_date": ctx.run_id,
        "backtest": analysis.get("backtest") or analysis["summary"].get("backtest"),
        "forward_calls": analysis["summary"].get("forward_calls") or [],
        "freshness": ctx.freshness.as_dict(),
    }
    commentary = ctx.extras.get("commentary") or generate_commentary(evidence)
    ctx.extras["commentary"] = commentary
    ctx.extras["narrative"] = commentary.as_dict()
    summary = _write_summary_stub(ctx, analysis, commentary)
    out = ctx.output_dir

    if mode in ("client", "both"):
        pdf = out / "trade_intelligence_report.pdf"
        build_report(out, pdf, mode="client")
        pack = out / "csv_pack"
        pack.mkdir(exist_ok=True)
        for name in ("port_pulse.csv", "port_history.csv", "port_daily_history.csv",
                     "signals_and_backtest.json", "forward_calls.csv", "run_summary.json"):
            src = out / name
            if src.exists():
                shutil.copyfile(src, pack / name)

    if mode in ("personal", "both"):
        (out / "summary.md").write_text(_markdown(analysis, summary))
        build_html(out, analysis, summary)
        build_report(out, out / "trade_intelligence_report_personal.pdf", mode="personal")


def verify(ctx, analysis):
    return run_checks(ctx, analysis)
