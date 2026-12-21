"""Interactive HTML brief for India Port & Trade Pulse."""
from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd

from products.trade_intelligence.fmt import na, num


def _esc(x) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    return html.escape(str(x))


def _pill(status: str) -> str:
    klass = {
        "CONGESTED": "warn",
        "ELEVATED": "watch",
        "NORMAL": "normal",
        "Likely more congested / delays next": "warn",
        "Likely easing / normal": "normal",
        "Watch / mixed": "watch",
    }.get(status, "na")
    return f'<span class="pill {klass}">{_esc(status)}</span>'


def _cell(x, kind="num") -> str:
    if kind == "pct":
        text = "n/a" if na(x, 1) == "n/a" else na(x, 1, True) + "%"
    elif kind == "occ":
        text = "n/a" if na(x, 1) == "n/a" else na(x, 1) + "%"
    elif kind == "int":
        text = num(x)
    else:
        text = num(x, 1) if not pd.isna(x) and float(x) != int(float(x)) else num(x)
    return f'<span class="num">{_esc(text)}</span>'


def _copy(summary: dict) -> dict:
    copy = summary.get("report_copy") or {}
    if copy:
        return copy
    return {
        "headline": summary.get("catchy_headline") or "",
        "layer1_whats_coming": summary.get("layman_summary") or "",
        "layer2_why_and_business": {"why": "", "business": ""},
        "layer3_track_record": {"summary": "", "examples": "", "limits": ""},
        "layer4_technical": {"chart_titles": {}, "explainers": {}, "analyst_bullets": []},
    }


def build_html(out_dir: Path, analysis: dict, summary: dict) -> Path:
    out_dir = Path(out_dir)
    df = analysis["table"]
    counts = analysis["counts"]
    copy = _copy(summary)
    layer2 = copy.get("layer2_why_and_business") or {}
    layer3 = copy.get("layer3_track_record") or {}
    layer4 = copy.get("layer4_technical") or {}
    titles = layer4.get("chart_titles") or {}
    explainers = layer4.get("explainers") or {}
    freshness = summary.get("freshness") or {}
    context = analysis.get("context") or {}
    backtest = analysis.get("backtest") or summary.get("backtest") or {}
    calls = ((backtest.get("today") or {}).get("calls") or [])
    overall = backtest.get("overall") or {}
    span = backtest.get("backtest_span") or {}
    hits = backtest.get("hits_and_misses") or []

    rows = []
    for r in df.itertuples():
        rows.append(
            "<tr data-status='{st}' data-name='{name}'>"
            "<td class='name'>{name}</td><td>{date}</td><td>{pill}</td>"
            "<td class='r'>{cargo}</td><td class='r'>{base}</td><td class='r'>{anch}</td>"
            "<td class='r'>{berthed}</td><td class='r'>{occ}</td><td class='r'>{teu}</td>"
            "</tr>".format(
                st=_esc(r.status),
                name=_esc(r.port),
                date=_esc(r.obs_date or "n/a"),
                pill=_pill(r.status),
                cargo=_cell(r.cargo_t),
                base=_cell(r.cargo_vs_baseline_pct, "pct"),
                anch=_cell(r.anchorage, "int"),
                berthed=_cell(r.berthed, "int"),
                occ=_cell(r.occupancy_pct, "occ"),
                teu=_cell(r.teu, "int"),
            )
        )

    call_rows = []
    for r in calls:
        hit = r.get("hit_rate_pct")
        n = r.get("calls_tested")
        hit_txt = "n/a" if hit is None else f"{hit}% ({n} past calls)"
        call_rows.append(
            "<tr data-name='{name}'><td>{name}</td><td>{pill}</td><td>{lead}</td><td class='r'>{hit}</td></tr>".format(
                name=_esc(r.get("port")),
                pill=_pill(r.get("call") or ""),
                lead=_esc(r.get("leading_signal") or "n/a"),
                hit=_esc(hit_txt),
            )
        )

    hit_rows = []
    for r in hits:
        klass = "normal" if r.get("correct") else "warn"
        hit_rows.append(
            "<tr><td>{p}</td><td>{d}</td><td>{call}</td><td>{nxt}</td>"
            "<td><span class='pill {k}'>{v}</span></td></tr>".format(
                p=_esc(str(r.get("port") or "").title()),
                d=_esc(r.get("decision_date")),
                call=_esc(r.get("call")),
                nxt=_esc(r.get("next_date")),
                k=klass,
                v=_esc(r.get("verdict") or ("Right" if r.get("correct") else "Wrong")),
            )
        )

    fresh_rows = []
    fallback_notes = []
    for src, row in freshness.items():
        status = "ok" if row.get("ok") else "degraded"
        if row.get("fallback") or row.get("fetch_status") == "fallback_fixture":
            status = "cached / stale"
            fallback_notes.append(f"{src} fell back to cached data.")
        fresh_rows.append(
            "<tr><td>{s}</td><td>{d}</td><td>{ok}</td><td class='endpoint'>{e}</td></tr>".format(
                s=_esc(src),
                d=_esc(row.get("last_updated") or "n/a"),
                ok=_esc(status),
                e=_esc(row.get("endpoint") or ""),
            )
        )

    downloads = []
    for name, label in (
        ("forward_calls.csv", "Forward calls CSV"),
        ("signals_and_backtest.json", "Backtest JSON"),
        ("port_pulse.csv", "Port pulse CSV"),
        ("port_history.csv", "Port history CSV"),
        ("trade_intelligence_report.pdf", "Client PDF"),
        ("summary.md", "Markdown summary"),
        ("run_summary.json", "Run summary JSON"),
    ):
        if (out_dir / name).exists() or name.endswith(".pdf") or name.endswith(".md"):
            downloads.append(f'<a class="dl" href="{name}">{label}</a>')

    chart_payload = {
        "ports": list(df["port"]),
        "cargo": [None if pd.isna(v) else float(v) for v in df["cargo_t"]],
        "anchorage": [None if pd.isna(v) else float(v) for v in df["anchorage"]],
        "status": list(df["status"]),
        "per": [
            {"name": p.get("port"), "hit": p.get("hit_rate_pct")}
            for p in (backtest.get("per_port") or [])
        ],
    }
    pulse = summary.get("pulse_index")
    pulse_txt = "n/a" if pulse is None else f"{float(pulse):.1f}"
    explainer_html = "".join(
        f"<p><b>{_esc(k.replace('_', ' '))}:</b> {_esc(v)}</p>" for k, v in explainers.items()
    )
    bullets = "".join(f"<li>{_esc(b)}</li>" for b in (layer4.get("analyst_bullets") or []))
    stale_caveat = ""
    if fallback_notes:
        stale_caveat = "<div class='note'><b>Freshness caveat.</b> " + _esc(" ".join(fallback_notes)) + "</div>"

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>India Port &amp; Trade Pulse · {_esc(summary.get('run_date'))}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"/>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:wght@500;600&display=swap" rel="stylesheet"/>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js" defer></script>
<style>
:root {{
  --ink:#141414; --muted:#5c6570; --line:#e6e1d8; --paper:#f7f5f1; --card:#fff;
  --navy:#0f1c2e; --warn:#b42318; --watch:#b45309; --normal:#1f7a4d; --na:#6b7280;
}}
* {{ box-sizing:border-box; }}
html {{ scroll-padding-top:84px; }}
html,body {{ margin:0; background:var(--paper); color:var(--ink);
  font-family:"IBM Plex Sans", ui-sans-serif, system-ui, sans-serif; }}
.num, td.r, .kpi b, table {{ font-variant-numeric: tabular-nums; }}
a {{ color:var(--navy); }}
.wrap {{ max-width:1180px; margin:0 auto; padding:28px 22px 80px; }}
header.hero {{ background:var(--navy); color:#f4efe6; padding:36px 0 28px; }}
header.hero .wrap {{ padding-top:0; padding-bottom:0; }}
.kicker {{ letter-spacing:.14em; font-size:11px; text-transform:uppercase; color:#c9b89a; }}
h1 {{ font-family:"IBM Plex Serif", Georgia, serif; font-weight:600; font-size:34px; line-height:1.15; margin:10px 0 8px; }}
.sub {{ color:#d9d1c3; font-size:14px; }}
nav.jump {{ position:sticky; top:0; z-index:20; background:rgba(247,245,241,.94); backdrop-filter:blur(8px);
  border-bottom:1px solid var(--line); }}
nav.jump .wrap {{ display:flex; gap:18px; flex-wrap:wrap; padding:12px 22px; }}
nav.jump a {{ text-decoration:none; font-size:13px; color:var(--muted); }}
.meaning {{ background:var(--card); border:1px solid var(--line); border-left:4px solid var(--navy);
  padding:22px 24px 18px; margin:22px 0 8px; }}
.meaning .eyebrow {{ letter-spacing:.14em; text-transform:uppercase; font-size:11px; color:var(--muted); }}
.meaning h2 {{ font-family:"IBM Plex Serif", Georgia, serif; font-size:28px; line-height:1.2; margin:8px 0 10px; }}
.meaning .layman {{ font-size:16px; line-height:1.55; color:#2b3138; margin:0; max-width:68ch; }}
.kpis {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:22px 0; }}
.kpi {{ background:var(--card); border:1px solid var(--line); padding:16px 16px 14px; }}
.kpi b {{ display:block; font-size:28px; letter-spacing:-.03em; }}
.kpi span {{ color:var(--muted); font-size:12px; }}
.kpi.warn b {{ color:var(--warn); }} .kpi.watch b {{ color:var(--watch); }} .kpi.normal b {{ color:var(--normal); }}
section {{ margin:36px 0; scroll-margin-top:84px; }}
h2 {{ font-family:"IBM Plex Serif", Georgia, serif; font-size:22px; margin:0 0 12px; }}
.note {{ background:#fff; border-left:3px solid var(--watch); padding:12px 14px; color:#3f3a32; font-size:14px; margin:12px 0; }}
.takeaway {{ color:#3f3a32; font-size:14px; margin:8px 0 0; }}
.toolbar {{ display:flex; gap:10px; flex-wrap:wrap; margin:0 0 12px; }}
input[type=search], select {{ border:1px solid var(--line); background:#fff; padding:8px 10px; font:inherit; min-width:180px; }}
#q {{ flex:1 1 280px; min-width:min(100%, 280px); }}
.table-scroll {{ overflow-x:auto; -webkit-overflow-scrolling:touch; background:#fff; border:1px solid var(--line); }}
table {{ width:100%; border-collapse:collapse; background:#fff; font-size:13px; }}
th, td {{ padding:8px 9px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ font-size:11px; letter-spacing:.04em; text-transform:uppercase; color:var(--muted); white-space:nowrap; }}
td.r, th.r {{ text-align:right; }}
td.endpoint {{ overflow-wrap:anywhere; }}
.swipe-hint {{ display:none; }}
.pill {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }}
.pill.warn {{ background:#f8e6e4; color:var(--warn); }}
.pill.watch {{ background:#f8ebd3; color:var(--watch); }}
.pill.normal {{ background:#e5f2ea; color:var(--normal); }}
.pill.na {{ background:#eee; color:var(--na); }}
.charts {{ display:grid; grid-template-columns:1fr; gap:18px; }}
.chart {{ background:#fff; border:1px solid var(--line); padding:8px; min-height:380px; }}
.fallback img {{ width:100%; height:auto; display:block; }}
details.drawer {{ background:#fff; border:1px solid var(--line); padding:12px 14px; margin:10px 0; }}
.downloads {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }}
.dl {{ border:1px solid var(--line); background:#fff; padding:8px 12px; text-decoration:none; font-size:13px; }}
.muted {{ color:var(--muted); }}
footer {{ margin-top:48px; color:var(--muted); font-size:12px; border-top:1px solid var(--line); padding-top:16px; }}
@media (max-width:800px) {{
  h1 {{ font-size:26px; }}
  .meaning {{ padding:18px 16px; }}
  .meaning h2 {{ font-size:22px; }}
  .kpis {{ grid-template-columns:1fr 1fr; }}
  .swipe-hint {{ display:block; color:var(--muted); font-size:12px; }}
  .chart {{ min-height:320px; }}
}}
</style>
</head>
<body>
<header class="hero"><div class="wrap">
  <div class="kicker">Data Hunter · Trade intelligence</div>
  <h1>India Port &amp; Trade Pulse</h1>
  <div class="sub">{_esc(summary.get('run_date'))} · {counts['scored']} of {counts['ports']} ports scored · missing values stay n/a</div>
</div></header>
<nav class="jump"><div class="wrap">
  <a href="#coming">What's next</a>
  <a href="#trends">Why these calls</a>
  <a href="#track">Past track record</a>
  <a href="#under">Under the hood</a>
  <a href="#freshness">Freshness</a>
</div></nav>
<div class="wrap">
  <section id="coming" class="meaning">
    <div class="eyebrow">What's likely to happen next</div>
    <h2>{_esc(copy.get('headline') or summary.get('catchy_headline'))}</h2>
    <p class="layman">{_esc(copy.get('layer1_whats_coming') or summary.get('layman_summary'))}</p>
  </section>
  <section id="overview">
    <div class="kpis">
      <div class="kpi warn"><b class="num">{len([c for c in calls if 'congested' in str(c.get('call'))])}</b><span>Likely more congested next</span></div>
      <div class="kpi normal"><b class="num">{len([c for c in calls if 'easing' in str(c.get('call'))])}</b><span>Likely easing / normal</span></div>
      <div class="kpi watch"><b class="num">{len([c for c in calls if 'mixed' in str(c.get('call')).lower() or 'Watch' in str(c.get('call'))])}</b><span>Watch / mixed</span></div>
      <div class="kpi"><b class="num">{_esc(overall.get('hit_rate_pct') if overall.get('hit_rate_pct') is not None else 'n/a')}%</b><span>Past queue calls that were right · {overall.get('correct', 'n/a')} of {overall.get('calls', 'n/a')}</span></div>
    </div>
    {stale_caveat}
    <p class="swipe-hint">Swipe the table sideways to see every column.</p>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Port</th><th>What's likely next</th><th>Leading signal</th><th class="r">This port's past hit rate</th></tr></thead>
        <tbody>{''.join(call_rows) or "<tr><td colspan='4'>n/a</td></tr>"}</tbody>
      </table>
    </div>
    <div class="downloads">{''.join(downloads)}</div>
  </section>
  <section id="trends">
    <h2>The leading trends behind these calls</h2>
    <p>{_esc(layer2.get('why'))}</p>
    <p>{_esc(layer2.get('business'))}</p>
    <div class="charts">
      <div>
        <div class="chart" id="chart-anch"></div>
        <p class="takeaway">A longer waiting line usually means ships, and the cargo on them, will take longer to get in.</p>
      </div>
      <div>
        <div class="chart" id="chart-cargo"></div>
        <p class="takeaway">This is how much cargo each port actually handled on the latest daily print.</p>
      </div>
      <div class="fallback">
        <p class="muted">Chart images</p>
        {"<img src='anchorage_queue.png' alt='Ships waiting outside each port'/>" if (out_dir / "anchorage_queue.png").exists() else ""}
        {"<img src='cargo_throughput.png' alt='Cargo handled at each port'/>" if (out_dir / "cargo_throughput.png").exists() else ""}
      </div>
    </div>
  </section>
  <section id="track">
    <h2>If this process ran in the past, would it have been right?</h2>
    <p>{_esc(layer3.get('summary'))}</p>
    <p>{_esc(layer3.get('examples'))}</p>
    <p>{_esc(layer3.get('limits'))}</p>
    <p class="muted">Real window: {_esc(span.get('first_date'))} to {_esc(span.get('last_date'))}.
    Prints stored: {_esc(span.get('n_prints'))}. Scored next-day calls: {_esc(overall.get('correct'))} right of {_esc(overall.get('calls'))}
    ({_esc(overall.get('hit_rate_pct'))}%). Coal month: {_esc(context.get('coal_month') or 'n/a')}.
    Steel month: {_esc(context.get('steel_month') or 'n/a')}. These monthly files are context only.</p>
    <div class="chart" id="chart-hit"></div>
    <p class="takeaway">Ports with more past next-day pairs have a more useful hit rate; a blank means there is not yet enough history.</p>
    <h2 style="margin-top:24px">Past hits and misses</h2>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Port</th><th>Decision date</th><th>What the rule called</th><th>Next print</th><th>Right or wrong</th></tr></thead>
        <tbody>{''.join(hit_rows) or "<tr><td colspan='5'>n/a</td></tr>"}</tbody>
      </table>
    </div>
  </section>
  <section id="under">
    <h2>Under the hood</h2>
    <p>These notes explain the technical measures in plain English before the full tables.</p>
    {explainer_html}
    <ul>{bullets}</ul>
    <p class="muted">Port Pulse index { _esc(pulse_txt) }. {counts['CONGESTED']} congested, {counts['ELEVATED']} elevated, {counts['NORMAL']} normal, {counts['n/a']} n/a.</p>
    <div class="toolbar">
      <input id="q" type="search" placeholder="Search port"/>
      <select id="sigf">
        <option value="">All statuses</option>
        <option>CONGESTED</option><option>ELEVATED</option><option>NORMAL</option><option>n/a</option>
      </select>
    </div>
    <div class="table-scroll">
      <table id="port-table">
        <thead><tr>
          <th>Port</th><th>Obs. date</th><th>Status</th>
          <th class="r">Cargo t</th><th class="r">Vs baseline</th><th class="r">Ships waiting</th>
          <th class="r">Berthed</th><th class="r">Berth use</th><th class="r">TEU</th>
        </tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
    </div>
    <details class="drawer">
      <summary>How the port board is scored</summary>
      <p>A port is marked congested if at least 8 ships are waiting or berth use is at least 90%. It is elevated if at least 4 ships are waiting, berth use is at least 75%, or cargo is at least 15% below the prior baseline. Missing numbers stay n/a. JNPA does not publish a waiting-ship count, so that field stays n/a. Python computes every figure.</p>
    </details>
  </section>
  <section id="freshness">
    <h2>Freshness &amp; provenance</h2>
    <div class="table-scroll">
      <table>
        <thead><tr><th>Source</th><th>Last updated</th><th>Status</th><th>Endpoint</th></tr></thead>
        <tbody>{''.join(fresh_rows)}</tbody>
      </table>
    </div>
  </section>
  <footer>Data Hunter · Figures adapted/derived; not official statistics; no endorsement. Missing = n/a.</footer>
</div>
<script>
const DATA = {json.dumps(chart_payload)};
function drawCharts() {{
  if (!window.Plotly) {{
    document.querySelectorAll('.chart').forEach(el => el.style.display = 'none');
    document.querySelectorAll('.fallback').forEach(el => el.style.display = 'block');
    return;
  }}
  document.querySelectorAll('.fallback').forEach(el => el.style.display = 'none');
  const color = s => s === 'CONGESTED' ? '#b42318' : s === 'ELEVATED' ? '#b45309' : s === 'NORMAL' ? '#1f7a4d' : '#9ca3af';
  const cargoY = DATA.ports.map((p,i) => DATA.cargo[i] == null ? 0 : DATA.cargo[i]);
  const anchY = DATA.ports.map((p,i) => DATA.anchorage[i] == null ? 0 : DATA.anchorage[i]);
  const narrow = window.innerWidth < 700;
  const left = narrow ? 108 : 128;
  Plotly.newPlot('chart-cargo', [{{
    type:'bar', orientation:'h', y:DATA.ports, x:cargoY,
    marker:{{color:DATA.status.map(color)}},
    text:DATA.cargo.map(v => v == null ? 'n/a' : v.toLocaleString()),
    textposition:'outside', cliponaxis:false,
    hovertemplate:'%{{y}}<br>%{{text}} t<extra></extra>'
  }}], {{
    margin:{{l:left,r:72,t:48,b:44}}, title:{json.dumps(titles.get('trends') or 'How much cargo each port handled')}, paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis:{{title:'Cargo handled, tonnes', automargin:true, gridcolor:'#eee', range:[0, Math.max(...cargoY) * 1.18 || 1]}},
    yaxis:{{automargin:true}},
    font:{{family:'IBM Plex Sans', size: narrow ? 11 : 12}}, height: narrow ? 340 : 380
  }}, {{displayModeBar:false, responsive:true}});
  Plotly.newPlot('chart-anch', [{{
    type:'bar', orientation:'h', y:DATA.ports, x:anchY,
    marker:{{color:DATA.status.map(color)}},
    text:DATA.anchorage.map(v => v == null ? 'n/a' : String(v)),
    textposition:'outside', cliponaxis:false,
    hovertemplate:'%{{y}}<br>%{{text}} waiting<extra></extra>'
  }}], {{
    margin:{{l:left,r:48,t:48,b:44}}, title:'How many ships are waiting outside each port', paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis:{{title:'Ships waiting', automargin:true, gridcolor:'#eee', range:[0, Math.max(...anchY, 1) * 1.25]}},
    yaxis:{{automargin:true}},
    font:{{family:'IBM Plex Sans', size: narrow ? 11 : 12}}, height: narrow ? 340 : 380
  }}, {{displayModeBar:false, responsive:true}});
  const hits = DATA.per.filter(d => d.hit !== null && d.hit !== undefined);
  Plotly.newPlot('chart-hit', [{{
    type:'bar', orientation:'h', y: hits.map(d => d.name), x: hits.map(d => d.hit),
    marker:{{color:'#1f4e79'}},
    hovertemplate:'%{{y}} %{{x:.1f}}% right<extra></extra>'
  }}], {{
    margin:{{l:left,r:24,t:48,b:44}}, title:{json.dumps(titles.get('track_record') or "How often each port's queue calls were right")},
    paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis:{{title:'Share of past queue calls that were right (%)', range:[0,100], gridcolor:'#eee'}},
    yaxis:{{automargin:true}},
    font:{{family:'IBM Plex Sans', size: narrow ? 11 : 12}}, height: 280
  }}, {{displayModeBar:false, responsive:true}});
}}
if (document.readyState === 'loading') {{
  document.addEventListener('DOMContentLoaded', () => setTimeout(drawCharts, 50));
}} else {{
  setTimeout(drawCharts, 50);
}}
window.addEventListener('load', () => setTimeout(drawCharts, 80));
function applyFilter() {{
  const q = document.getElementById('q').value.toLowerCase();
  const sig = document.getElementById('sigf').value;
  document.querySelectorAll('#port-table tbody tr').forEach(tr => {{
    const okQ = !q || tr.dataset.name.toLowerCase().includes(q);
    const okS = !sig || tr.dataset.status === sig;
    tr.style.display = okQ && okS ? '' : 'none';
  }});
}}
document.getElementById('q').addEventListener('input', applyFilter);
document.getElementById('sigf').addEventListener('change', applyFilter);
</script>
</body>
</html>
"""
    path = out_dir / "report.html"
    path.write_text(page)
    return path
