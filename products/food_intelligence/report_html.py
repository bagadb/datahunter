"""Self-contained interactive HTML brief with Plotly charts and a static fallback."""
from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd

from products.food_intelligence.fmt import na, sgn


def _esc(x) -> str:
    return html.escape("" if x is None or (isinstance(x, float) and pd.isna(x)) else str(x))


def _endpoint_html(url) -> str:
    text = _esc(url or "")
    if "://" in text:
        scheme, rest = text.split("://", 1)
        return scheme + "://" + rest.replace("/", "/<wbr>")
    return text.replace("/", "/<wbr>")


def _pill(signal: str, detail: str | None = None) -> str:
    label = detail or signal
    klass = {
        "WARNING": "warn",
        "WATCH": "watch",
        "EASING": "normal",
        "INSUFFICIENT DATA": "na",
    }.get(signal, "na")
    if detail and "base effect" in detail:
        klass = "watch"
    return f'<span class="pill {klass}">{_esc(label)}</span>'


def _num(x, d=1, sign=False, suf="") -> str:
    return f'<span class="num">{_esc(na(x, d, sign, suf))}</span>'


def build_html(out_dir: Path, analysis: dict, summary: dict) -> Path:
    out_dir = Path(out_dir)
    df = analysis["table"].copy()
    states = analysis["states"]
    rain = analysis["rain_anom"]
    counts = analysis["counts"]
    food = next((h for h in summary.get("cpi_headline") or [] if h.get("code") == "01.1"), None)
    gen = next((h for h in summary.get("cpi_headline") or [] if str(h.get("series", "")).startswith("CPI (General")), None)
    commentary = summary.get("commentary") or ""
    catchy = summary.get("catchy_headline") or ""
    layman = summary.get("layman_summary") or ""
    freshness = summary.get("freshness") or {}
    downloads = []
    for name, label in (
        ("pressure_scores.csv", "Pressure scores CSV"),
        ("mandi_national.csv", "National mandi CSV"),
        ("mandi_states.csv", "State mandi CSV"),
        ("cpi_items.csv", "CPI items CSV"),
        ("food_inflation_report.pdf", "Client PDF"),
        ("summary.md", "Markdown summary"),
        ("run_summary.json", "Run summary JSON"),
    ):
        if (out_dir / name).exists():
            downloads.append(f'<a class="dl" href="{name}">{label}</a>')

    rows_html = []
    for r in df.itertuples():
        rows_html.append(
            "<tr data-signal='{sig}' data-name='{name}'>"
            "<td class='name'>{name}</td>"
            "<td>{pill}</td>"
            "<td class='r'>{score}</td>"
            "<td class='r'>{mom}</td>"
            "<td class='r'>{yoy}</td>"
            "<td class='r'>{cpi}</td>"
            "<td class='r'>{wt}</td>"
            "<td class='r'>{states}</td>"
            "<td>{cov}</td>"
            "<td>{speed}</td>"
            "<td class='r'>{r0}</td>"
            "<td>{track}</td>"
            "</tr>".format(
                sig=_esc(r.signal),
                name=_esc(r.commodity),
                pill=_pill(r.signal, getattr(r, "signal_detail", r.signal)),
                score=_num(r.pressure_score, 2, True),
                mom=_num(r.mandi_mom_pct, 1, True, "%"),
                yoy=_num(r.mandi_yoy_pct, 1, True, "%"),
                cpi=_num(r.cpi_yoy_pct, 2, True, "%"),
                wt=_num(r.cpi_weight_pct, 2),
                states=_esc(int(r.n_states_mom)),
                cov=_esc(r.coverage_flag),
                speed=_esc(getattr(r, "speed_label", "Unknown")),
                r0=_num(getattr(r, "trail_corr_k0", None), 2),
                track=_esc(getattr(r, "trail_link", "n/a")),
            )
        )

    state_rows = []
    if states is not None and len(states):
        my, mm = analysis["mandi_ym"]
        latest = states[(states.year == my) & (states.month == mm)].copy()
        latest = latest.sort_values(["label", "mom_pct"], ascending=[True, False])
        for r in latest.itertuples():
            state_rows.append(
                "<tr data-name='{c} {s}'><td>{c}</td><td>{s}</td><td class='r'>{p}</td>"
                "<td class='r'>{m}</td><td class='r'>{y}</td></tr>".format(
                    c=_esc(r.label), s=_esc(r.state),
                    p=_num(r.price, 0), m=_num(r.mom_pct, 1, True, "%"), y=_num(r.yoy_pct, 1, True, "%"),
                )
            )

    rain_rows = []
    if rain is not None and len(rain):
        for r in rain.itertuples():
            rain_rows.append(
                f"<tr><td>{_esc(r.month)}</td><td class='r'>{_num(r.rain_mm, 1)}</td>"
                f"<td class='r'>{_num(r.normal_mm, 1)}</td><td class='r'>{_num(r.anomaly_pct, 1, True, '%')}</td></tr>"
            )

    fresh_rows = []
    for src, row in freshness.items():
        fresh_rows.append(
            f"<tr><td>{_esc(src)}</td><td>{_esc(row.get('last_updated') or 'n/a')}</td>"
            f"<td>{'ok' if row.get('ok') else 'degraded'}</td>"
            f"<td class='muted endpoint'>{_endpoint_html(row.get('endpoint'))}</td></tr>"
        )

    chart_payload = {
        "commodities": df.commodity.tolist(),
        "scores": [None if pd.isna(x) else round(float(x), 3) for x in df.pressure_score],
        "signals": df.signal.tolist(),
        "mom": [None if pd.isna(x) else round(float(x), 2) for x in df.mandi_mom_pct],
        "yoy": [None if pd.isna(x) else round(float(x), 2) for x in df.mandi_yoy_pct],
        "cpi": [None if pd.isna(x) else round(float(x), 2) for x in df.cpi_yoy_pct],
    }

    scored = counts["total"] - counts["INSUFFICIENT DATA"]
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>India Food-Inflation Early-Warning · {_esc(summary.get('run_date'))}</title>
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
nav.jump a:hover {{ color:var(--ink); }}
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
.note {{ background:#fff; border-left:3px solid var(--watch); padding:12px 14px; color:#3f3a32; font-size:14px; }}
.toolbar {{ display:flex; gap:10px; flex-wrap:wrap; margin:0 0 12px; }}
input[type=search], select {{ border:1px solid var(--line); background:#fff; padding:8px 10px; font:inherit; min-width:180px; }}
#q {{ flex:1 1 280px; min-width:min(100%, 280px); width:min(100%, 360px); }}
.table-scroll {{ overflow-x:auto; -webkit-overflow-scrolling:touch; background:#fff; border:1px solid var(--line); }}
.table-scroll.tall {{ max-height:min(70vh, 640px); overflow:auto; }}
table {{ width:100%; border-collapse:collapse; background:#fff; font-size:13px; }}
th, td {{ padding:8px 9px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ font-size:11px; letter-spacing:.04em; text-transform:uppercase; color:var(--muted); cursor:pointer; white-space:nowrap;
  position:sticky; top:0; background:#fff; z-index:2; }}
td.r, th.r {{ text-align:right; }}
td.endpoint {{ overflow-wrap:anywhere; word-break:normal; }}
.swipe-hint {{ display:none; }}
.pill {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; letter-spacing:.02em; white-space:nowrap; }}
.pill.warn {{ background:#f8e6e4; color:var(--warn); }}
.pill.watch {{ background:#f8ebd3; color:var(--watch); }}
.pill.normal {{ background:#e5f2ea; color:var(--normal); }}
.pill.na {{ background:#eee; color:var(--na); }}
.charts {{ display:grid; grid-template-columns:1fr; gap:18px; }}
.chart {{ background:#fff; border:1px solid var(--line); padding:8px; min-height:420px; }}
.fallback img {{ width:100%; height:auto; display:block; }}
details.drawer {{ background:#fff; border:1px solid var(--line); padding:12px 14px; margin:10px 0; }}
details.drawer summary {{ cursor:pointer; font-weight:600; }}
.downloads {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }}
.dl {{ border:1px solid var(--line); background:#fff; padding:6px 10px; text-decoration:none; font-size:12px; }}
.muted {{ color:var(--muted); }}
footer {{ margin-top:48px; color:var(--muted); font-size:12px; border-top:1px solid var(--line); padding-top:16px; }}
@media (max-width:800px) {{
  html {{ scroll-padding-top:108px; }}
  h1 {{ font-size:26px; }}
  .meaning {{ padding:18px 16px; }}
  .meaning h2 {{ font-size:22px; }}
  .kpis {{ grid-template-columns:1fr 1fr; }}
  section {{ scroll-margin-top:108px; }}
  #q, select {{ width:100%; min-width:0; flex-basis:100%; }}
  .chart {{ min-height:360px; }}
  .swipe-hint {{ display:block; color:var(--muted); font-size:12px; margin:-4px 0 10px; }}
  #freshness table, #freshness thead, #freshness tbody, #freshness tr, #freshness th, #freshness td {{
    display:block; width:100%;
  }}
  #freshness thead {{ display:none; }}
  #freshness tr {{ border-bottom:1px solid var(--line); padding:8px 0; }}
  #freshness td {{ border:0; padding:2px 10px; }}
  #freshness td.endpoint {{ max-width:none; }}
}}
</style>
</head>
<body>
<header class="hero"><div class="wrap">
  <div class="kicker">Data Hunter · Food intelligence</div>
  <h1>India Food-Inflation Early-Warning</h1>
  <div class="sub">{_esc(summary.get('run_date'))} · Mandi {_esc(summary.get('mandi_latest_month'))}
  {" · month-to-date" if summary.get("mandi_latest_is_month_to_date") else ""} · CPI {_esc(summary.get('cpi_latest_month'))}
  · v{_esc(summary.get('code_version'))}</div>
</div></header>
<nav class="jump"><div class="wrap">
  <a href="#meaning">What this means</a>
  <a href="#overview">Overview</a>
  <a href="#signals">Signals</a>
  <a href="#commodities">Commodities &amp; States</a>
  <a href="#context">Context</a>
  <a href="#freshness">Freshness &amp; Provenance</a>
</div></nav>
<div class="wrap">
  <section id="meaning" class="meaning">
    <div class="eyebrow">What this actually means</div>
    <h2>{_esc(catchy)}</h2>
    <p class="layman">{_esc(layman)}</p>
  </section>
  <section id="overview">
    <div class="kpis">
      <div class="kpi warn"><b class="num">{counts['WARNING']}</b><span>WARNING · MoM ≥ 5% and YoY accelerating</span></div>
      <div class="kpi watch"><b class="num">{counts['WATCH']}</b><span>WATCH · net upward pressure</span></div>
      <div class="kpi normal"><b class="num">{counts['EASING']}</b><span>EASING / NORMAL · {counts['EASING_base_effect']} on base effect</span></div>
      <div class="kpi"><b class="num">{_esc(na(food['inflation'], 2, suf='%') if food else 'n/a')}</b><span>Official CPI Food YoY · headline {_esc(na(gen['inflation'], 2, suf='%') if gen else 'n/a')}</span></div>
    </div>
    {"<div class='note'><b>Month-to-date notice.</b> The latest mandi month is a partial snapshot, not a closed month.</div>" if summary.get("mandi_latest_is_month_to_date") else ""}
    <p>{_esc(commentary)}</p>
    <p class="muted">{counts['total']} commodities tracked: {scored} scored ({counts['WARNING']} + {counts['WATCH']} + {counts['EASING']}). Missing values are n/a.</p>
    <div class="downloads">{''.join(downloads)}</div>
  </section>

  <section id="signals">
    <h2>Signals</h2>
    <div class="charts">
      <div class="chart" id="chart-score"></div>
      <div class="chart" id="chart-yoy"></div>
      <div class="fallback">
        <p class="muted">Static fallback if interactive charts cannot load.</p>
        {"<img src='early_warning.png' alt='Pressure score and YoY comparison'/>" if (out_dir / "early_warning.png").exists() else ""}
        {"<img src='score_drivers.png' alt='Score drivers'/>" if (out_dir / "score_drivers.png").exists() else ""}
      </div>
    </div>
  </section>

  <section id="commodities">
    <h2>Commodities &amp; States</h2>
    <p class="swipe-hint">Swipe the tables sideways to see every column.</p>
    <div class="toolbar">
      <input id="q" type="search" placeholder="Search commodity or state"/>
      <select id="sigf">
        <option value="">All signals</option>
        <option>WARNING</option><option>WATCH</option><option>EASING</option><option>INSUFFICIENT DATA</option>
      </select>
    </div>
    <div class="table-scroll">
    <table id="score-table">
      <thead><tr>
        <th data-k="0">Commodity</th><th data-k="1">Signal</th><th class="r" data-k="2">Score</th>
        <th class="r" data-k="3">Mandi MoM</th><th class="r" data-k="4">Mandi YoY</th>
        <th class="r" data-k="5">CPI YoY</th><th class="r" data-k="6">Weight</th>
        <th class="r" data-k="7">States</th><th data-k="8">Coverage</th><th data-k="9">Speed</th>
        <th class="r" data-k="10">r same mo</th><th data-k="11">Tracking</th>
      </tr></thead>
      <tbody>
        {''.join(rows_html)}
      </tbody>
    </table>
    </div>
    <h2 style="margin-top:28px">Latest state mandi prints</h2>
    <div class="table-scroll tall">
    <table id="state-table">
      <thead><tr><th>Commodity</th><th>State</th><th class="r">Price Rs/qtl</th><th class="r">MoM</th><th class="r">YoY</th></tr></thead>
      <tbody>{''.join(state_rows)}</tbody>
    </table>
    </div>
  </section>

  <section id="context">
    <h2>Context</h2>
    <p class="muted">Rainfall is context only. CCKP ERA5 currently lags the live mandi month.</p>
    <div class="table-scroll">
    <table>
      <thead><tr><th>Month</th><th class="r">Rain mm</th><th class="r">Normal mm</th><th class="r">Anomaly</th></tr></thead>
      <tbody>{''.join(rain_rows) or "<tr><td colspan='4'>n/a</td></tr>"}</tbody>
    </table>
    </div>
    <details class="drawer">
      <summary>Methodology</summary>
      <p>Pressure score = CPI weight × (0.5 × mandi MoM % + 0.5 × YoY acceleration). WARNING: mandi up 5%+ and YoY accelerating. WATCH: score &gt; 0. EASING: score ≤ 0. Confidence tiers are retired. The LLM never calculates metrics.</p>
    </details>
  </section>

  <section id="freshness">
    <h2>Freshness &amp; Provenance</h2>
    <div class="table-scroll">
    <table>
      <thead><tr><th>Source</th><th>Last updated</th><th>Status</th><th>Endpoint</th></tr></thead>
      <tbody>{''.join(fresh_rows)}</tbody>
    </table>
    </div>
    <details class="drawer">
      <summary>Audit trail</summary>
      <p>Run date {_esc(summary.get('run_date'))}. Git SHA {_esc(summary.get('git_sha'))}. Code version {_esc(summary.get('code_version'))}. Generation status {_esc(summary.get('generation_status'))}. Raw snapshots are stored per date under data_cache/.</p>
      <p>Figures adapted/derived; not official statistics; no endorsement.</p>
    </details>
  </section>
  <footer>Data Hunter · Python computes every indicator. Commentary is grounded or deterministic. Missing = n/a.</footer>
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
  const color = s => s === 'WARNING' ? '#b42318' : s === 'WATCH' ? '#b45309' : s === 'EASING' ? '#1f7a4d' : '#9ca3af';
  const scored = DATA.commodities.map((c,i) => ({{c, s:DATA.scores[i], sig:DATA.signals[i], yoy:DATA.yoy[i], cpi:DATA.cpi[i]}})).filter(d => d.s !== null);
  scored.sort((a,b) => a.s - b.s);
  const narrow = window.innerWidth < 700;
  const chartH = narrow ? 560 : 520;
  const yoyH = narrow ? 600 : 540;
  const fontSize = narrow ? 11 : 12;
  Plotly.newPlot('chart-score', [{{
    type:'bar', orientation:'h', y:scored.map(d => d.c), x:scored.map(d => d.s),
    marker:{{color:scored.map(d => color(d.sig))}},
    hovertemplate:'%{{y}}<br>score %{{x:.2f}}<extra></extra>'
  }}], {{
    margin:{{l:8,r:18,t:40,b:52}}, title:'Pressure score', paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis:{{title:'Score', zeroline:true, gridcolor:'#eee', automargin:true}}, yaxis:{{automargin:true}},
    font:{{family:'IBM Plex Sans', size:fontSize}},
    height:chartH
  }}, {{displayModeBar:false, responsive:true}});
  Plotly.newPlot('chart-yoy', [
    {{type:'bar', orientation:'h', name:'Mandi YoY %', y:scored.map(d => d.c), x:scored.map(d => d.yoy), marker:{{color:'#1f4e79'}},
      hovertemplate:'%{{y}} mandi %{{x:.1f}}%<extra></extra>'}},
    {{type:'bar', orientation:'h', name:'CPI YoY %', y:scored.map(d => d.c), x:scored.map(d => d.cpi), marker:{{color:'#7a5c3e'}},
      hovertemplate:'%{{y}} CPI %{{x:.1f}}%<extra></extra>'}}
  ], {{
    barmode:'group', margin:{{l:8,r:18,t:40,b:narrow ? 72 : 56}}, title:'Mandi YoY vs official CPI YoY',
    paper_bgcolor:'#fff', plot_bgcolor:'#fff', yaxis:{{automargin:true}}, xaxis:{{automargin:true, gridcolor:'#eee'}},
    font:{{family:'IBM Plex Sans', size:fontSize}},
    height:yoyH, legend:{{orientation:'h', y: narrow ? -0.18 : -0.12}}
  }}, {{displayModeBar:false, responsive:true}});
}}
if (document.readyState === 'loading') {{
  document.addEventListener('DOMContentLoaded', () => setTimeout(drawCharts, 50));
}} else {{
  setTimeout(drawCharts, 50);
}}
window.addEventListener('load', () => setTimeout(drawCharts, 50));
let resizeTimer = null;
window.addEventListener('resize', () => {{
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(drawCharts, 160);
}});
function applyFilter() {{
  const q = document.getElementById('q').value.toLowerCase();
  const sig = document.getElementById('sigf').value;
  document.querySelectorAll('#score-table tbody tr').forEach(tr => {{
    const okQ = !q || tr.dataset.name.toLowerCase().includes(q);
    const okS = !sig || tr.dataset.signal === sig;
    tr.style.display = okQ && okS ? '' : 'none';
  }});
  document.querySelectorAll('#state-table tbody tr').forEach(tr => {{
    tr.style.display = !q || tr.dataset.name.toLowerCase().includes(q) ? '' : 'none';
  }});
}}
document.getElementById('q').addEventListener('input', applyFilter);
document.getElementById('sigf').addEventListener('change', applyFilter);
document.querySelectorAll('#score-table th').forEach(th => {{
  th.addEventListener('click', () => {{
    const k = +th.dataset.k; const tb = document.querySelector('#score-table tbody');
    const rows = [...tb.querySelectorAll('tr')];
    const dir = th.dataset.dir === 'asc' ? 'desc' : 'asc'; th.dataset.dir = dir;
    rows.sort((a,b) => {{
      const av = a.children[k].innerText.replace(/[%+,]/g,''); const bv = b.children[k].innerText.replace(/[%+,]/g,'');
      const an = parseFloat(av), bn = parseFloat(bv);
      const cmp = (!isNaN(an) && !isNaN(bn)) ? an-bn : av.localeCompare(bv);
      return dir === 'asc' ? cmp : -cmp;
    }});
    rows.forEach(r => tb.appendChild(r));
  }});
}});
</script>
</body>
</html>
"""
    path = out_dir / "report.html"
    path.write_text(page)
    return path
