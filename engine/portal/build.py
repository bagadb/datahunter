"""Discover product runs and write a zero-backend static portal."""
from __future__ import annotations

import html
import json
import re
import shutil
import zipfile
from datetime import date, datetime
from pathlib import Path

from engine.approval import normalize as approval_fields
from engine.portal.evidence import build_evidence
from engine.product import list_products, load_config

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PRODUCT_BLURB = {
    "food_intelligence": "Wholesale mandi pressure against official CPI food inflation.",
    "trade_intelligence": "Daily cargo, anchorage queues, berth occupancy and the India Port Pulse.",
}


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _dates(product_out: Path) -> list[str]:
    if not product_out.exists():
        return []
    found = []
    for child in product_out.iterdir():
        if child.is_dir() and DATE_RE.match(child.name) and (child / "run_summary.json").exists():
            found.append(child.name)
    return sorted(found, reverse=True)


def _freshness(run_date: str | None, summary: dict) -> tuple[str, str]:
    if not run_date:
        return "No run", "na"
    if summary.get("generation_status") not in (None, "ok"):
        return "Check failed", "warn"
    try:
        age = (date.today() - date.fromisoformat(run_date)).days
    except ValueError:
        return "Dated", "watch"
    if age <= 1:
        return "Current", "normal"
    if age <= 3:
        return "Aging", "watch"
    return "Stale", "warn"


def _kpis(product: str, summary: dict) -> list[tuple[str, str]]:
    if product == "food_intelligence":
        groups = summary.get("call_groups") or ((summary.get("backtest") or {}).get("today") or {}).get("groups") or {}
        if groups:
            return [
                (str(len(groups.get("Likely pricier next") or [])), "Likely pricier next"),
                (str(len(groups.get("Likely to cool off next") or [])), "Likely to cool off"),
                (str(len(groups.get("Mixed") or [])), "Mixed"),
            ]
        counts = summary.get("signal_counts") or summary.get("counts") or {}
        return [
            (str(counts.get("WARNING", "n/a")), "WARNING"),
            (str(counts.get("WATCH", "n/a")), "WATCH"),
            (str(counts.get("EASING", "n/a")), "EASING"),
        ]
    if product == "trade_intelligence":
        calls = summary.get("forward_calls") or ((summary.get("backtest") or {}).get("today") or {}).get("calls") or []
        if calls:
            busy = sum(1 for c in calls if "congested" in str(c.get("call") or ""))
            easing = sum(1 for c in calls if "easing" in str(c.get("call") or ""))
            mixed = sum(1 for c in calls if "mixed" in str(c.get("call") or "").lower() or "Watch" in str(c.get("call") or ""))
            return [
                (str(busy), "Likely more congested"),
                (str(easing), "Likely easing"),
                (str(mixed), "Watch / mixed"),
            ]
        counts = summary.get("counts") or {}
        pulse = summary.get("pulse_index")
        return [
            ("n/a" if pulse is None else f"{float(pulse):.1f}", "Pulse index"),
            (str(counts.get("CONGESTED", "n/a")), "CONGESTED"),
            (str(counts.get("ELEVATED", "n/a")), "ELEVATED"),
        ]
    return [(str(summary.get("generation_status") or "n/a"), "Status")]


def _pills(product: str, summary: dict) -> list[tuple[str, str]]:
    if product == "food_intelligence":
        counts = summary.get("signal_counts") or summary.get("counts") or {}
        pills = []
        if counts.get("WARNING"):
            pills.append(("WARNING", "warn"))
        if counts.get("WATCH"):
            pills.append(("WATCH", "watch"))
        if counts.get("EASING") and not counts.get("WARNING"):
            pills.append(("EASING", "normal"))
        return pills or [("Watching", "na")]
    if product == "trade_intelligence":
        counts = summary.get("counts") or {}
        pills = []
        if counts.get("CONGESTED"):
            pills.append(("CONGESTED", "warn"))
        if counts.get("ELEVATED"):
            pills.append(("ELEVATED", "watch"))
        if counts.get("NORMAL") and not counts.get("CONGESTED"):
            pills.append(("NORMAL", "normal"))
        if counts.get("n/a"):
            pills.append((f"{counts.get('n/a')} n/a", "na"))
        return pills or [("n/a", "na")]
    return []


def _pdf_name(cfg: dict) -> str:
    return (cfg.get("report") or {}).get("client_pdf") or "report.pdf"


def _zip_csv(src_dir: Path, dest: Path) -> bool:
    pack = src_dir / "csv_pack"
    files = sorted(pack.glob("*")) if pack.exists() else sorted(src_dir.glob("*.csv"))
    files = [p for p in files if p.is_file()]
    if not files:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, path.name)
    return True


def _wrap_report(page: str, *, product: str, title: str, run_date: str, dates: list[str], pdf_name: str, has_zip: bool) -> str:
    options = []
    for d in dates:
        selected = " selected" if d == run_date else ""
        options.append(f'<option value="../../{product}/{d}/report.html"{selected}>{_esc(d)}</option>')
    downloads = []
    if has_zip:
        downloads.append('<a href="csv_pack.zip">CSV pack</a>')
    downloads.append(f'<a href="{_esc(pdf_name)}">Client PDF</a>')
    bar = f"""
<style>
.portal-bar {{
  position: sticky; top: 0; z-index: 50;
  background: #0f1c2e; color: #f4efe6;
  border-bottom: 1px solid #1c3148;
}}
.portal-bar .inner {{
  max-width: 1180px; margin: 0 auto; padding: 10px 18px;
  display: flex; gap: 12px; align-items: center; flex-wrap: wrap;
}}
.portal-bar a {{ color: #f4efe6; text-decoration: none; font-size: 13px; }}
.portal-bar .home {{ font-weight: 600; letter-spacing: .02em; }}
.portal-bar .spacer {{ flex: 1; }}
.portal-bar select {{
  background: #173049; color: #f4efe6; border: 1px solid #34506c;
  padding: 7px 8px; font: inherit; font-size: 13px; min-height: 36px;
}}
.portal-bar .dl {{
  border: 1px solid #34506c; padding: 7px 10px; min-height: 36px;
  display: inline-flex; align-items: center;
}}
nav.jump {{ top: 52px !important; }}
@media (max-width: 800px) {{
  .portal-bar .inner {{ padding: 10px 14px; gap: 8px; }}
  .portal-bar .spacer {{ display: none; }}
  .portal-bar label {{ display: flex; align-items: center; gap: 6px; width: 100%; }}
  .portal-bar select {{ flex: 1; }}
  nav.jump {{ top: 108px !important; }}
}}
</style>
<div class="portal-bar"><div class="inner">
  <a class="home" href="../../../index.html">Portal home</a>
  <span>{_esc(title)}</span>
  <span class="spacer"></span>
  <label>Archive <select onchange="if(this.value) location.href=this.value">{''.join(options)}</select></label>
  {''.join(downloads)}
  <a href="../../../bts/index.html?product={product}&amp;date={run_date}">Evidence &amp; raw data → /bts</a>
</div></div>
"""
    if "<body>" in page:
        page = page.replace("<body>", "<body>" + bar, 1)
    else:
        page = bar + page
    return page


def _card(product: str, cfg: dict, run_date: str | None, summary: dict, base: str) -> str:
    title = cfg.get("name") or product
    blurb = PRODUCT_BLURB.get(product) or cfg.get("description") or ""
    headline = summary.get("catchy_headline") or ""
    approval = approval_fields(summary)
    badge, klass = _freshness(run_date, summary)
    kpis = "".join(
        f'<div class="kpi"><b>{_esc(val)}</b><span>{_esc(label)}</span></div>'
        for val, label in _kpis(product, summary)
    )
    pills = "".join(f'<span class="pill {klass_}">{_esc(label)}</span>' for label, klass_ in _pills(product, summary))
    if run_date:
        actions = f"""
        <div class="actions">
          <a class="btn primary" href="{base}/report.html">Open Interactive Brief</a>
          <a class="btn" href="{base}/{_esc(_pdf_name(cfg))}">Client PDF</a>
          <a class="btn" href="{base}/csv_pack.zip">CSV Pack</a>
        </div>"""
        date_txt = run_date
    else:
        actions = '<p class="muted">No published run yet.</p>'
        date_txt = "n/a"
    return f"""
    <article class="card">
      <div class="card-top">
        <div>
          <div class="kicker">{_esc(cfg.get('short_name') or product)}</div>
          <h2>{_esc(title)}</h2>
          {f'<p class="catchy">{_esc(headline)}</p>' if headline else ''}
        </div>
        <span class="pill {klass}">{_esc(badge)}</span>
      </div>
      <p class="blurb">{_esc(blurb)}</p>
      <div class="meta">Review <b>{_esc(approval['approval_status'].replace('_', ' '))}</b></div>
      <div class="meta">Latest run <b class="num">{_esc(date_txt)}</b></div>
      <div class="kpis">{kpis}</div>
      <div class="pills">{pills}</div>
      {actions}
    </article>"""


def _index_html(cards: str, built_at: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Data Hunter · Intelligence reports</title>
<link rel="preconnect" href="https://fonts.googleapis.com"/>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:wght@500;600&display=swap" rel="stylesheet"/>
<style>
:root {{
  --ink:#141414; --muted:#5c6570; --line:#e4dfd6; --paper:#f6f4ef; --card:#fff;
  --navy:#0f1c2e; --warn:#b42318; --watch:#b45309; --normal:#1f7a4d; --na:#6b7280;
}}
* {{ box-sizing:border-box; }}
html,body {{ margin:0; background:var(--paper); color:var(--ink);
  font-family:"IBM Plex Sans", ui-sans-serif, system-ui, sans-serif; }}
.num, .kpi b {{ font-variant-numeric: tabular-nums; }}
a {{ color:inherit; }}
.wrap {{ max-width:1120px; margin:0 auto; padding:0 22px; }}
header.mast {{ background:var(--navy); color:#f4efe6; padding:28px 0 34px; }}
.mast-top {{ display:flex; justify-content:space-between; gap:12px; align-items:center; }}
.mast-top a {{ color:#f4efe6; text-decoration:none; font-size:13px; }}
.brand {{ letter-spacing:.16em; text-transform:uppercase; font-size:11px; color:#c9b89a; }}
h1 {{ font-family:"IBM Plex Serif", Georgia, serif; font-weight:600; font-size:42px; line-height:1.08; margin:14px 0 10px; max-width:16ch; }}
.dek {{ color:#d9d1c3; max-width:62ch; font-size:16px; line-height:1.5; margin:0; }}
main {{ padding:28px 0 72px; }}
.grid {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
.card {{ background:var(--card); border:1px solid var(--line); padding:22px 22px 18px; }}
.card-top {{ display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }}
.kicker {{ letter-spacing:.12em; text-transform:uppercase; font-size:11px; color:var(--muted); }}
h2 {{ font-family:"IBM Plex Serif", Georgia, serif; font-size:24px; line-height:1.18; margin:6px 0 0; }}
.catchy {{ font-family:"IBM Plex Serif", Georgia, serif; font-size:16px; line-height:1.35; color:#1f2933; margin:8px 0 0; }}
.blurb {{ color:#3d4450; line-height:1.45; margin:12px 0; }}
.meta {{ color:var(--muted); font-size:13px; }}
.kpis {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin:16px 0 12px; }}
.kpi {{ border-top:1px solid var(--line); padding-top:8px; }}
.kpi b {{ display:block; font-size:26px; letter-spacing:-.03em; }}
.kpi span {{ color:var(--muted); font-size:12px; }}
.pills {{ display:flex; gap:6px; flex-wrap:wrap; min-height:24px; }}
.pill {{ display:inline-block; padding:3px 8px; border-radius:999px; font-size:11px; font-weight:600; }}
.pill.warn {{ background:#f8e6e4; color:var(--warn); }}
.pill.watch {{ background:#f8ebd3; color:var(--watch); }}
.pill.normal {{ background:#e5f2ea; color:var(--normal); }}
.pill.na {{ background:#eee; color:var(--na); }}
.actions {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:16px; }}
.btn {{ display:inline-flex; align-items:center; justify-content:center; min-height:42px; padding:0 12px;
  border:1px solid var(--line); text-decoration:none; font-size:13px; background:#fff; }}
.btn.primary {{ background:var(--navy); color:#f4efe6; border-color:var(--navy); }}
.muted {{ color:var(--muted); }}
footer {{ border-top:1px solid var(--line); padding:18px 0 36px; color:var(--muted); font-size:12px; }}
@media (max-width:800px) {{
  h1 {{ font-size:32px; }}
  .grid {{ grid-template-columns:1fr; }}
  .card {{ padding:18px 16px; }}
  .actions {{ flex-direction:column; }}
  .btn {{ width:100%; }}
}}
</style>
</head>
<body>
<header class="mast"><div class="wrap">
  <div class="mast-top"><div class="brand">Data Hunter · Intelligence</div><a href="bts/index.html">Evidence &amp; raw data → /bts</a></div>
  <h1>Daily briefs, computed in the open.</h1>
  <p class="dek">Institutional notes from official prints. Every figure is calculated in Python. Missing values stay n/a. Adapted and derived; not official statistics; no endorsement.</p>
</div></header>
<main class="wrap">
  <div class="grid">
    {cards}
  </div>
</main>
<footer><div class="wrap">Built { _esc(built_at) } · Static portal · No server required. · <a href="bts/index.html">Evidence &amp; raw data → /bts</a></div></footer>
</body>
</html>
"""


def build_portal(workdir: Path, output: Path, cname: str | None = "datahunter.shreyasl.work") -> Path:
    workdir = Path(workdir)
    output = Path(output)
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    cards = []
    for product in list_products():
        cfg = load_config(product)
        product_out = workdir / "output" / product
        dates = _dates(product_out)
        latest = dates[0] if dates else None
        summary = _read_json(product_out / latest / "run_summary.json") if latest else {}
        for run_date in dates:
            src = product_out / run_date
            dest = output / "r" / product / run_date
            shutil.copytree(src, dest)
            has_zip = _zip_csv(src, dest / "csv_pack.zip")
            report = dest / "report.html"
            title = cfg.get("name") or product
            if report.exists():
                wrapped = _wrap_report(
                    report.read_text(),
                    product=product,
                    title=title,
                    run_date=run_date,
                    dates=dates,
                    pdf_name=_pdf_name(cfg),
                    has_zip=has_zip,
                )
                report.write_text(wrapped)
            else:
                report.write_text(
                    _wrap_report(
                        f"<html><body><p>{_esc(title)} · {_esc(run_date)}</p></body></html>",
                        product=product,
                        title=title,
                        run_date=run_date,
                        dates=dates,
                        pdf_name=_pdf_name(cfg),
                        has_zip=has_zip,
                    )
                )
        base = f"r/{product}/{latest}" if latest else ""
        cards.append(_card(product, cfg, latest, summary, base))

    built_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    (output / "index.html").write_text(_index_html("\n".join(cards), built_at))
    build_evidence(workdir, output)
    (output / ".nojekyll").write_text("")
    if cname:
        (output / "CNAME").write_text(cname.strip() + "\n")
    return output / "index.html"
