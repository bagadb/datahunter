"""Build the static /bts evidence ledger from run outputs and raw snapshots."""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.approval import normalize as approval_fields
from engine.ingestion.pdf import PdfExtractError, extract_text
from engine.product import list_products, load_config

IST = timezone(timedelta(hours=5, minutes=30))

PUBLISHERS = {
    "agmarknet": ("Directorate of Marketing & Inspection, MoA&FW", None),
    "mospi_cpi": ("Ministry of Statistics and Programme Implementation", None),
    "cpi_weights": ("Ministry of Statistics and Programme Implementation", None),
    "cckp": ("World Bank Climate Change Knowledge Portal", None),
    "data_gov_in": ("data.gov.in, Government of India", None),
    "paradip": ("Paradip Port Authority", "DH-0874"),
    "jnpa": ("Jawaharlal Nehru Port Authority", "DH-0872"),
    "mangalore": ("New Mangalore Port Authority", "DH-2176"),
    "chennai": ("Chennai Port Authority", "DH-1591"),
    "deendayal": ("Deendayal Port Authority", "DH-1567"),
    "coal": ("Ministry of Coal", "DH-1592"),
    "steel": ("Ministry of Steel", "DH-1593"),
    "grid_india": ("Grid-India", "DH-1443"),
}

SOURCE_MATCH = {
    "agmarknet": ("agmarknet.gov.in",),
    "mospi_cpi": ("mospi.gov.in/api/cpi", "getcpidata"),
    "cpi_weights": ("annex_5.3", "annex"),
    "cckp": ("cckp",),
    "data_gov_in": ("data.gov.in",),
    "paradip": ("paradip",),
    "jnpa": ("jnpa", "jnport", "daily_status"),
    "mangalore": ("mangalore",),
    "chennai": ("chennai",),
    "deendayal": ("deendayal",),
    "coal": ("coal",),
    "steel": ("steel",),
    "grid_india": ("grid",),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _to_ist(value: str | None) -> str | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def _sqlite_times(workdir: Path, product: str, run_date: str) -> tuple[str | None, str | None]:
    db = workdir / "data" / "report_factory.sqlite"
    if not db.exists():
        return None, None
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT started_at, finished_at FROM runs WHERE product=? AND run_date=? ORDER BY finished_at DESC LIMIT 1",
            (product, run_date),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None, None
    return row[0], row[1]


def _snapshot_url(path: Path) -> str:
    if path.suffix.lower() == ".json":
        try:
            payload = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            return ""
        if isinstance(payload, dict):
            return str(payload.get("_url") or "")
    return path.name


def _matches(source: str, path: Path, url: str) -> bool:
    needles = SOURCE_MATCH.get(source, (source,))
    hay = f"{path.name} {url}".lower()
    return any(n.lower() in hay for n in needles)


def _freshness_badge(ok: bool, last_updated: str | None, run_date: str, daily: bool) -> str:
    if not ok or not last_updated:
        return "Missing (n/a)"
    observed = str(last_updated)[:10]
    try:
        if len(observed) == 7:
            obs = datetime.strptime(observed + "-01", "%Y-%m-%d").date()
            run = datetime.strptime(run_date, "%Y-%m-%d").date()
            months = (run.year - obs.year) * 12 + (run.month - obs.month)
            return "Stale" if months > 2 else "Fresh"
        obs = datetime.strptime(observed, "%Y-%m-%d").date()
        run = datetime.strptime(run_date, "%Y-%m-%d").date()
        lag = (run - obs).days
        limit = 2 if daily else 45
        return "Stale" if lag > limit else "Fresh"
    except ValueError:
        return "Fresh" if ok else "Missing (n/a)"


def _csv_rows(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open(newline="") as fh:
        return max(sum(1 for _ in csv.reader(fh)) - 1, 0)


def _missing_notes(product: str, out_dir: Path, freshness: dict) -> list[str]:
    notes = []
    for source, row in freshness.items():
        if row.get("fallback") or row.get("fetch_status") == "fallback_fixture":
            notes.append(
                f"{source}: live fetch failed or timed out; used bundled fixture/cached snapshot. "
                f"Freshness is stale. {row.get('live_error') or row.get('error') or ''}".strip()
            )
        elif not row.get("ok"):
            notes.append(f"{source}: source missing or failed; published values stay n/a. {row.get('error') or ''}".strip())
        for err in row.get("errors") or []:
            notes.append(f"{source}: {err}")
    if product == "trade_intelligence":
        path = out_dir / "port_pulse.csv"
        if path.exists():
            with path.open(newline="") as fh:
                for row in csv.DictReader(fh):
                    missing = [k for k, v in row.items() if v in ("", "n/a") and k not in ("source",)]
                    if missing:
                        notes.append(f"{row.get('port')}: {', '.join(missing)} = n/a")
    if product == "food_intelligence":
        path = out_dir / "pressure_scores.csv"
        if path.exists():
            with path.open(newline="") as fh:
                rows = list(csv.DictReader(fh))
            insufficient = [r["commodity"] for r in rows if r.get("signal") == "INSUFFICIENT DATA"]
            if insufficient:
                notes.append("Insufficient data, score left blank: " + ", ".join(insufficient))
            blank_scores = sum(1 for r in rows if not (r.get("pressure_score") or "").strip())
            notes.append(f"pressure_score blank on {blank_scores} of {len(rows)} commodities; blanks are not filled.")
    return notes or ["No missing source was recorded for this run."]


def _pipeline(product: str, cfg: dict, out_dir: Path, raw_count: int, summary: dict, validation: dict) -> list[dict]:
    thresholds = cfg.get("thresholds") or {}
    formula = "; ".join(f"{k}={v}" for k, v in thresholds.items())
    checks = validation.get("n_checks") or len(validation.get("checks") or [])
    failed = validation.get("n_failed") or 0
    if product == "food_intelligence":
        stages = [
            ("Raw Ingestion", f"{raw_count} raw snapshot files", "Agmarknet, MoSPI CPI, CPI weights, CCKP rainfall, data.gov.in"),
            ("Normalization & Schema Validation", f"{_csv_rows(out_dir / 'mandi_national.csv')} national mandi rows; {_csv_rows(out_dir / 'mandi_states.csv')} state rows; {_csv_rows(out_dir / 'cpi_items.csv')} CPI rows", "Monthly mandi and CPI series aligned by commodity; missing months stay blank"),
            ("Deterministic Metrics & Formulas", f"{_csv_rows(out_dir / 'pressure_scores.csv')} commodity scores", "Pressure score = CPI weight × (0.5 × mandi MoM % + 0.5 × YoY acceleration). " + formula),
            ("Programmatic Verification", f"{checks} checks, {failed} failed", "Original food-intelligence verification suite plus engine schema checks"),
            ("Commentary & Report Rendering", "client PDF, CSV pack, HTML brief, Markdown summary", f"Commentary source: {summary.get('commentary_source') or 'deterministic fallback or not recorded in final summary'}"),
        ]
    elif product == "trade_intelligence":
        stages = [
            ("Raw Ingestion", f"{raw_count} raw snapshot files, including archived daily PDFs", "Port PDFs are copied before extraction because ports overwrite the same filenames"),
            ("Normalization & Schema Validation", f"{_csv_rows(out_dir / 'port_history.csv')} history rows; {_csv_rows(out_dir / 'port_pulse.csv')} port rows", "Unparsed fields stay empty and publish as n/a"),
            ("Deterministic Metrics & Formulas", f"pulse index {summary.get('pulse_index') if summary.get('pulse_index') is not None else 'n/a'}", "CONGESTED / ELEVATED / NORMAL from anchorage, occupancy and throughput drop. " + formula),
            ("Programmatic Verification", f"{checks} checks, {failed} failed", "Parsed cargo and anchorage are checked against the archived PDF text"),
            ("Commentary & Report Rendering", "client PDF, CSV pack, HTML brief, Markdown summary", f"Commentary source: {summary.get('commentary_source') or 'deterministic fallback or not recorded in final summary'}"),
        ]
    else:
        stages = [
            ("Raw Ingestion", f"{raw_count} raw snapshot files", "Snapshots copied from the run cache"),
            ("Normalization & Schema Validation", "see processed CSV files", "Product-specific normalization"),
            ("Deterministic Metrics & Formulas", formula or "see product config", "Python computes every published figure"),
            ("Programmatic Verification", f"{checks} checks, {failed} failed", "Validation ledger"),
            ("Commentary & Report Rendering", "report outputs", "Client and personal artifacts"),
        ]
    return [
        {"step": i, "name": name, "counts": counts, "detail": detail}
        for i, (name, counts, detail) in enumerate(stages, start=1)
    ]


def _verdict(summary: dict, validation: dict) -> str:
    if summary.get("generation_status") not in (None, "ok") or validation.get("ok") is False:
        return "FAIL"
    warnings = [c for c in validation.get("checks") or [] if (not c.get("ok")) and c.get("severity") == "warning"]
    if warnings:
        return "WARN"
    return "PASS"


def _copy_raw(cache_dir: Path, dest: Path) -> list[dict]:
    files = []
    if not cache_dir.exists():
        return files
    for src in sorted(p for p in cache_dir.rglob("*") if p.is_file()):
        rel = src.relative_to(cache_dir)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        kind = src.suffix.lower().lstrip(".") or "bin"
        text_href = None
        if src.suffix.lower() == ".pdf":
            try:
                text = extract_text(src)
            except PdfExtractError as exc:
                text = f"PDF text extraction failed: {exc}"
            text_path = target.with_suffix(target.suffix + ".txt")
            text_path.write_text(text)
            text_href = str(text_path.relative_to(dest.parent.parent.parent))
        files.append({
            "name": str(rel),
            "href": None,  # filled by caller with site-relative path
            "path": target,
            "kind": kind,
            "bytes": target.stat().st_size,
            "sha256": _sha256(target),
            "url": _snapshot_url(src),
            "text_href": text_href,
        })
    return files


def build_evidence(workdir: Path, site: Path) -> Path:
    workdir = Path(workdir)
    site = Path(site)
    bts = site / "bts"
    bts.mkdir(parents=True, exist_ok=True)
    catalog = {"products": []}

    for product in list_products():
        cfg = load_config(product)
        product_out = workdir / "output" / product
        runs = []
        if product_out.exists():
            dates = sorted(
                (p.name for p in product_out.iterdir() if p.is_dir() and (p / "run_summary.json").exists() and p.name[:4].isdigit()),
                reverse=True,
            )
        else:
            dates = []
        for run_date in dates:
            out_dir = product_out / run_date
            summary = _read_json(out_dir / "run_summary.json")
            validation = _read_json(out_dir / "validation.json") or summary.get("validation") or {}
            freshness = summary.get("freshness") or {}
            started = summary.get("started_at")
            finished = summary.get("finished_at")
            if not started or not finished:
                sql_started, sql_finished = _sqlite_times(workdir, product, run_date)
                started = started or sql_started
                finished = finished or sql_finished

            raw_dir = bts / "raw" / product / run_date
            raw_files = _copy_raw(workdir / "data_cache" / product / run_date, raw_dir)
            for item in raw_files:
                rel = item["path"].relative_to(bts)
                item["href"] = str(rel).replace("\\", "/")
                if item["text_href"]:
                    item["text_href"] = str(item["path"].with_suffix(item["path"].suffix + ".txt").relative_to(bts)).replace("\\", "/")
                item.pop("path")

            processed_dir = bts / "processed" / product / run_date
            processed_dir.mkdir(parents=True, exist_ok=True)
            processed = []
            for src in sorted(out_dir.glob("*.csv")) + [
                out_dir / "run_summary.json",
                out_dir / "validation.json",
                out_dir / "signals_and_backtest.json",
            ]:
                if not src.exists():
                    continue
                dest = processed_dir / src.name
                shutil.copy2(src, dest)
                processed.append({
                    "name": src.name,
                    "href": str(dest.relative_to(bts)).replace("\\", "/"),
                    "kind": src.suffix.lower().lstrip("."),
                    "bytes": dest.stat().st_size,
                    "sha256": _sha256(dest),
                    "rows": _csv_rows(src) if src.suffix == ".csv" else None,
                })

            sources = []
            daily = product == "trade_intelligence"
            for source, row in freshness.items():
                publisher, registry = PUBLISHERS.get(source, (source, None))
                registry = row.get("registry") or registry or "n/a"
                matched = [f for f in raw_files if _matches(source, Path(f["name"]), f.get("url") or "")]
                primary = matched[0] if matched else None
                used_fallback = bool(row.get("fallback") or row.get("fetch_status") == "fallback_fixture")
                ok = bool(row.get("ok")) and primary is not None
                if summary.get("offline_fixtures"):
                    http_label = "fixture"
                elif used_fallback:
                    http_label = "fallback"
                elif row.get("ok"):
                    http_label = "fetched"
                else:
                    http_label = "failed"
                badge = _freshness_badge(ok, row.get("last_updated"), run_date, daily and source in {"paradip", "jnpa", "mangalore", "chennai", "deendayal", "grid_india"})
                if used_fallback and badge != "Missing (n/a)":
                    badge = "Stale"
                sources.append({
                    "source": source,
                    "registry": registry,
                    "publisher": publisher,
                    "endpoint": row.get("endpoint") or "n/a",
                    "http": http_label,
                    "fetched_at_utc": row.get("fetched_at"),
                    "fetched_at_ist": _to_ist(row.get("fetched_at")),
                    "observed": row.get("last_updated") or "n/a",
                    "badge": badge,
                    "sha256": primary["sha256"] if primary else "n/a",
                    "bytes": primary["bytes"] if primary else None,
                    "files": len(matched),
                    "href": primary["href"] if primary else None,
                })

            fetched = sum(1 for s in sources if s["badge"] != "Missing (n/a)")
            missing = sum(1 for s in sources if s["badge"] == "Missing (n/a)")
            checks = []
            for check in validation.get("checks") or []:
                if check.get("ok"):
                    status = "PASS"
                elif check.get("severity") == "warning":
                    status = "WARN"
                else:
                    status = "FAIL"
                checks.append({
                    "name": check.get("name"),
                    "status": status,
                    "rule": check.get("name"),
                    "observed": check.get("detail") or ("passed" if check.get("ok") else "failed"),
                })

            approval = approval_fields(summary)
            runs.append({
                "date": run_date,
                "provenance": {
                    "run_date": run_date,
                    "started_at_utc": started or "n/a",
                    "finished_at_utc": finished or "n/a",
                    "started_at_ist": _to_ist(started) or "n/a",
                    "finished_at_ist": _to_ist(finished) or "n/a",
                    "code_version": summary.get("code_version") or "n/a",
                    "engine_version": summary.get("engine_version") or summary.get("code_version") or "n/a",
                    "git_sha": summary.get("git_sha") or "n/a",
                    "verdict": _verdict(summary, validation),
                    "sources_fetched": fetched,
                    "sources_missing": missing,
                    "offline_fixtures": bool(summary.get("offline_fixtures")),
                    "generation_status": summary.get("generation_status") or "n/a",
                    "catchy_headline": summary.get("catchy_headline") or "n/a",
                    "layman_summary": summary.get("layman_summary") or "n/a",
                    "approval_status": approval["approval_status"],
                    "approved_by": approval["approved_by"] or "n/a",
                    "reviewed_at": approval["reviewed_at"] or "n/a",
                    "commentary_source": summary.get("commentary_source") or "n/a",
                },
                "sources": sources,
                "pipeline": _pipeline(product, cfg, out_dir, len(raw_files), summary, validation),
                "missing": _missing_notes(product, out_dir, freshness),
                "checks": checks,
                "raw_files": raw_files,
                "processed_files": processed,
            })
        catalog["products"].append({
            "id": product,
            "name": cfg.get("name") or product,
            "runs": runs,
        })

    path = bts / "evidence.json"
    path.write_text(json.dumps(catalog, indent=2))
    (bts / "index.html").write_text(BTS_HTML)
    return path


BTS_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Behind the scenes · Data Hunter</title>
<link rel="preconnect" href="https://fonts.googleapis.com"/>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:wght@500;600&display=swap" rel="stylesheet"/>
<style>
:root { --ink:#141414; --muted:#5c6570; --line:#e4dfd6; --paper:#f6f4ef; --card:#fff; --navy:#0f1c2e; --warn:#b42318; --watch:#b45309; --normal:#1f7a4d; --na:#6b7280; }
* { box-sizing:border-box; }
html,body { margin:0; background:var(--paper); color:var(--ink); font-family:"IBM Plex Sans", ui-sans-serif, system-ui, sans-serif; }
.num, td.r, .kpi b, table, pre { font-variant-numeric: tabular-nums; }
a { color:var(--navy); }
.wrap { max-width:1180px; margin:0 auto; padding:0 22px; }
header.mast { background:var(--navy); color:#f4efe6; padding:22px 0 26px; }
.top { display:flex; justify-content:space-between; gap:12px; align-items:center; }
.brand { letter-spacing:.16em; text-transform:uppercase; font-size:11px; color:#c9b89a; }
.top a { color:#f4efe6; text-decoration:none; font-size:13px; }
h1 { font-family:"IBM Plex Serif", Georgia, serif; font-weight:600; font-size:36px; line-height:1.1; margin:12px 0 8px; }
.dek { color:#d9d1c3; max-width:68ch; margin:0; line-height:1.5; }
main { padding:22px 0 72px; }
.toolbar, .card { background:var(--card); border:1px solid var(--line); }
.toolbar { padding:14px; display:flex; gap:10px; flex-wrap:wrap; margin-bottom:14px; }
label { font-size:12px; color:var(--muted); display:flex; flex-direction:column; gap:4px; }
select, input[type=search] { border:1px solid var(--line); background:#fff; padding:8px 10px; font:inherit; min-height:40px; }
.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:0 0 14px; }
.kpi { background:var(--card); border:1px solid var(--line); padding:12px 14px; }
.kpi b { display:block; font-size:18px; letter-spacing:-.02em; overflow-wrap:anywhere; }
.kpi span { color:var(--muted); font-size:12px; }
section { margin:22px 0; }
h2 { font-family:"IBM Plex Serif", Georgia, serif; font-size:22px; margin:0 0 10px; }
.table-scroll { overflow:auto; background:#fff; border:1px solid var(--line); }
table { width:100%; min-width:1080px; border-collapse:collapse; font-size:12.5px; }
th, td { padding:8px 9px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
th { font-size:11px; letter-spacing:.04em; text-transform:uppercase; color:var(--muted); white-space:nowrap; background:#fff; position:sticky; top:0; }
td.r, th.r { text-align:right; }
td.endpoint, td.hash { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; overflow-wrap:anywhere; max-width:240px; }
#checks { min-width:720px; }
.pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; white-space:nowrap; }
.pill.warn, .pill.FAIL, .pill.Stale { background:#f8e6e4; color:var(--warn); }
.pill.watch, .pill.WARN { background:#f8ebd3; color:var(--watch); }
.pill.normal, .pill.PASS, .pill.Fresh, .pill.approved { background:#e5f2ea; color:var(--normal); }
.pill.pending_review, .pill.watch { background:#f8ebd3; color:var(--watch); }
.pill.na, .pill.Missing { background:#eee; color:var(--na); }
.review { background:#fff; border:1px solid var(--line); padding:16px 18px; margin:0 0 14px; }
.review .eyebrow { letter-spacing:.12em; text-transform:uppercase; font-size:11px; color:var(--muted); }
.review h2 { margin:6px 0 8px; }
.review p { margin:0 0 8px; line-height:1.5; }
.steps { display:grid; gap:10px; }
.step { background:#fff; border:1px solid var(--line); padding:14px 16px; }
.step b { display:block; margin-bottom:4px; }
.muted { color:var(--muted); }
.inspector { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.pane { background:#fff; border:1px solid var(--line); min-height:320px; display:flex; flex-direction:column; }
.pane header { padding:10px 12px; border-bottom:1px solid var(--line); display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
.pane pre { margin:0; padding:12px; overflow:auto; max-height:480px; font-size:12px; line-height:1.45; white-space:pre-wrap; }
.tabs { display:flex; gap:6px; }
.tabs button, .pane button, .pane a.btn { border:1px solid var(--line); background:#fff; padding:7px 10px; font:inherit; font-size:12px; cursor:pointer; text-decoration:none; color:var(--ink); }
.tabs button.on { background:var(--navy); color:#fff; border-color:var(--navy); }
details.ledger { background:#fff; border:1px solid var(--line); padding:12px 14px; }
.swipe { display:none; color:var(--muted); font-size:12px; }
footer { border-top:1px solid var(--line); padding:18px 0 36px; color:var(--muted); font-size:12px; }
@media (max-width:800px) {
  h1 { font-size:28px; }
  .kpis, .inspector { grid-template-columns:1fr; }
  .swipe { display:block; }
  .toolbar label, .toolbar select { width:100%; }
}
</style>
</head>
<body>
<header class="mast"><div class="wrap">
  <div class="top"><div class="brand">Data Hunter · Evidence</div><a href="../index.html">Portal home</a></div>
  <h1>Behind the scenes</h1>
  <p class="dek">The raw snapshots, processing steps, and verification checks behind each published brief. Missing values stay n/a.</p>
</div></header>
<main class="wrap">
  <div class="toolbar">
    <label>Product <select id="product"></select></label>
    <label>Run date <select id="run"></select></label>
  </div>
  <div class="kpis" id="provenance"></div>
  <div class="review" id="review"></div>
  <section>
    <h2>Source freshness and integrity</h2>
    <p class="swipe">Swipe the table sideways to see hashes and downloads.</p>
    <div class="table-scroll"><table id="sources"><thead><tr>
      <th>Registry</th><th>Publisher</th><th>Endpoint</th><th>Fetch</th><th>Fetched IST</th><th>Observed</th><th>Freshness</th><th>SHA-256</th><th class="r">Bytes</th><th>Raw</th>
    </tr></thead><tbody></tbody></table></div>
  </section>
  <section>
    <h2>How we processed it</h2>
    <div class="steps" id="pipeline"></div>
    <div class="card" style="padding:14px 16px; margin-top:10px"><b>Missing and dropped values</b><ul id="missing"></ul></div>
  </section>
  <section>
    <h2>Raw and intermediate data</h2>
    <div class="inspector">
      <div class="pane">
        <header>
          <div class="tabs"><button class="on" data-side="raw">Raw snapshots</button></div>
          <select id="raw-file"></select>
          <input id="raw-q" type="search" placeholder="Search raw text"/>
          <button id="raw-copy" type="button">Copy</button>
          <a class="btn" id="raw-dl" href="#">Download</a>
        </header>
        <pre id="raw-view">Select a raw snapshot.</pre>
      </div>
      <div class="pane">
        <header>
          <div class="tabs"><button class="on" data-side="processed">Processed tables</button></div>
          <select id="proc-file"></select>
          <input id="proc-q" type="search" placeholder="Search table"/>
          <button id="proc-copy" type="button">Copy</button>
          <a class="btn" id="proc-dl" href="#">Download</a>
        </header>
        <pre id="proc-view">Select a processed file.</pre>
      </div>
    </div>
  </section>
  <section>
    <h2>Programmatic validation ledger</h2>
    <div class="toolbar">
      <input id="check-q" type="search" placeholder="Filter checks"/>
      <select id="check-status"><option value="">All statuses</option><option>PASS</option><option>WARN</option><option>FAIL</option></select>
    </div>
    <p class="swipe">Swipe the ledger sideways on a phone.</p>
    <div class="table-scroll"><table id="checks"><thead><tr><th>Check</th><th>Status</th><th>Expected rule</th><th>Observed</th></tr></thead><tbody></tbody></table></div>
  </section>
</main>
<footer><div class="wrap">Static evidence ledger · timestamps in IST (UTC+5:30) and UTC · missing = n/a</div></footer>
<script>
let CATALOG = {products:[]};
let RAW_TEXT = "";
let PROC_TEXT = "";
const $ = id => document.getElementById(id);
function esc(s){ return String(s ?? "").replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function pill(text){
  const key = String(text).startsWith("Missing") ? "Missing" : text;
  return `<span class="pill ${esc(key)}">${esc(text)}</span>`;
}
function currentProduct(){ return CATALOG.products.find(p => p.id === $("product").value) || CATALOG.products[0]; }
function currentRun(){
  const p = currentProduct();
  return (p.runs || []).find(r => r.date === $("run").value) || (p.runs || [])[0];
}
function fillRuns(){
  const p = currentProduct();
  $("run").innerHTML = (p.runs || []).map(r => `<option value="${esc(r.date)}">${esc(r.date)}</option>`).join("");
}
function render(){
  const run = currentRun();
  if (!run) { $("provenance").innerHTML = "<div class='kpi'><b>n/a</b><span>No run published</span></div>"; return; }
  const p = run.provenance;
  $("provenance").innerHTML = [
    [p.run_date, "Run date"],
    [p.started_at_ist, "Started IST"],
    [p.finished_at_ist, "Finished IST"],
    [p.finished_at_utc, "Finished UTC"],
    [p.verdict, "Validation verdict"],
    [p.git_sha, "Git SHA"],
    [p.code_version + " / engine " + p.engine_version, "Code / engine"],
    [p.sources_fetched + " fetched", "Sources fetched"],
    [p.sources_missing + " missing (n/a)", "Sources missing"],
    [p.approval_status, "Approval status"],
    [p.approved_by, "Approved by"],
    [p.reviewed_at, "Reviewed at"]
  ].map(([v,l]) => `<div class="kpi"><b class="num">${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
  $("review").innerHTML = `<div class="eyebrow">Human review</div>
    <h2>${esc(p.catchy_headline)}</h2>
    <p>${esc(p.layman_summary)}</p>
    <p>${pill(p.approval_status)} <span class="muted">Approved by ${esc(p.approved_by)} · Reviewed at ${esc(p.reviewed_at)} · Commentary ${esc(p.commentary_source)}</span></p>`;
  $("sources").querySelector("tbody").innerHTML = run.sources.map(s => `<tr>
    <td>${esc(s.registry)}</td><td>${esc(s.publisher)}<div class="muted">${esc(s.source)}</div></td>
    <td class="endpoint" title="${esc(s.endpoint)}">${esc(s.endpoint)}</td><td>${esc(s.http)}</td><td class="num">${esc(s.fetched_at_ist || "n/a")}</td>
    <td class="num">${esc(s.observed)}</td><td>${pill(s.badge)}</td>
    <td class="hash">${esc(s.sha256)}</td><td class="r num">${s.bytes == null ? "n/a" : esc(s.bytes)}</td>
    <td>${s.href ? `<a href="${esc(s.href)}">Download</a>` : "n/a"}</td>
  </tr>`).join("");
  $("pipeline").innerHTML = run.pipeline.map(s => `<div class="step"><b>${s.step}. ${esc(s.name)}</b><div>${esc(s.counts)}</div><div class="muted">${esc(s.detail)}</div></div>`).join("");
  $("missing").innerHTML = run.missing.map(n => `<li>${esc(n)}</li>`).join("");
  $("raw-file").innerHTML = run.raw_files.map(f => `<option value="${esc(f.text_href || f.href)}" data-dl="${esc(f.href)}">${esc(f.name)}</option>`).join("");
  $("proc-file").innerHTML = run.processed_files.map(f => `<option value="${esc(f.href)}">${esc(f.name)}</option>`).join("");
  renderChecks();
  loadSide("raw");
  loadSide("proc");
}
function renderChecks(){
  const run = currentRun();
  const q = $("check-q").value.toLowerCase();
  const st = $("check-status").value;
  $("checks").querySelector("tbody").innerHTML = (run.checks || []).filter(c => {
    const okQ = !q || (c.name + " " + c.observed).toLowerCase().includes(q);
    const okS = !st || c.status === st;
    return okQ && okS;
  }).map(c => `<tr><td>${esc(c.name)}</td><td>${pill(c.status)}</td><td>${esc(c.rule)}</td><td>${esc(c.observed)}</td></tr>`).join("");
}
async function loadSide(side){
  const sel = side === "raw" ? $("raw-file") : $("proc-file");
  const view = side === "raw" ? $("raw-view") : $("proc-view");
  const dl = side === "raw" ? $("raw-dl") : $("proc-dl");
  const q = (side === "raw" ? $("raw-q") : $("proc-q")).value.toLowerCase();
  if (!sel.value) { view.textContent = "n/a"; return; }
  const opt = sel.selectedOptions[0];
  dl.href = side === "raw" ? (opt.dataset.dl || sel.value) : sel.value;
  const res = await fetch(sel.value);
  let text = await res.text();
  if (sel.value.endsWith(".json")) {
    try { text = JSON.stringify(JSON.parse(text), null, 2); } catch (e) {}
  }
  if (side === "raw") RAW_TEXT = text; else PROC_TEXT = text;
  if (q) text = text.split("\n").filter(line => line.toLowerCase().includes(q)).join("\n") || "No matching lines.";
  view.textContent = text;
}
async function boot(){
  const params = new URLSearchParams(location.search);
  CATALOG = await (await fetch("evidence.json")).json();
  $("product").innerHTML = CATALOG.products.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  if (params.get("product")) $("product").value = params.get("product");
  fillRuns();
  if (params.get("date")) $("run").value = params.get("date");
  render();
}
$("product").addEventListener("change", () => { fillRuns(); render(); });
$("run").addEventListener("change", render);
$("check-q").addEventListener("input", renderChecks);
$("check-status").addEventListener("change", renderChecks);
$("raw-file").addEventListener("change", () => loadSide("raw"));
$("proc-file").addEventListener("change", () => loadSide("proc"));
$("raw-q").addEventListener("input", () => loadSide("raw"));
$("proc-q").addEventListener("input", () => loadSide("proc"));
$("raw-copy").addEventListener("click", () => navigator.clipboard.writeText(RAW_TEXT));
$("proc-copy").addEventListener("click", () => navigator.clipboard.writeText(PROC_TEXT));
boot();
</script>
</body>
</html>
"""
