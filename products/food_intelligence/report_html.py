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


def _pill(call: str) -> str:
    klass = {
        "Likely pricier next": "warn",
        "Likely to cool off next": "normal",
        "Mixed": "watch",
        "WARNING": "warn",
        "WATCH": "watch",
        "EASING": "normal",
        "INSUFFICIENT DATA": "na",
    }.get(call, "na")
    return f'<span class="pill {klass}">{_esc(call)}</span>'


def _num(x, d=1, sign=False, suf="") -> str:
    return f'<span class="num">{_esc(na(x, d, sign, suf))}</span>'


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
    df = analysis["table"].copy()
    states = analysis["states"]
    rain = analysis["rain_anom"]
    counts = analysis["counts"]
    backtest = analysis.get("backtest") or summary.get("backtest") or {}
    copy = _copy(summary)
    layer2 = copy.get("layer2_why_and_business") or {}
    layer3 = copy.get("layer3_track_record") or {}
    layer4 = copy.get("layer4_technical") or {}
    titles = layer4.get("chart_titles") or {}
    explainers = layer4.get("explainers") or {}
    food = next((h for h in summary.get("cpi_headline") or [] if h.get("code") == "01.1"), None)
    gen = next((h for h in summary.get("cpi_headline") or [] if str(h.get("series", "")).startswith("CPI (General")), None)
    freshness = summary.get("freshness") or {}
    calls = ((backtest.get("today") or {}).get("calls") or [])
    overall = ((backtest.get("overall") or {}).get("next_release") or {})
    span = backtest.get("backtest_span") or {}
    hits = backtest.get("hits_and_misses") or []
    per = backtest.get("per_commodity") or []

    downloads = []
    for name, label in (
        ("forward_calls.csv", "Forward calls CSV"),
        ("signals_and_backtest.json", "Backtest JSON"),
        ("pressure_scores.csv", "Pressure scores CSV"),
        ("mandi_national.csv", "National mandi CSV"),
        ("cpi_items.csv", "CPI items CSV"),
        ("food_inflation_report.pdf", "Client PDF"),
        ("summary.md", "Markdown summary"),
        ("run_summary.json", "Run summary JSON"),
    ):
        if (out_dir / name).exists():
            downloads.append(f'<a class="dl" href="{name}">{label}</a>')

    call_rows = []
    for r in calls:
        hit = r.get("same_direction_hit_rate_pct")
        n = r.get("same_direction_calls_tested")
        if hit is None:
            hit = r.get("commodity_hit_rate_next_release_pct")
            n = r.get("commodity_calls_tested")
        hit_txt = "n/a" if hit is None else f"{hit}% ({n} past calls)"
        call_rows.append(
            "<tr data-name='{name}' data-signal='{call}'>"
            "<td class='name'>{name}</td><td>{pill}</td><td>{lead}</td><td class='r'>{hit}</td></tr>".format(
                name=_esc(r.get("commodity")),
                call=_esc(r.get("call")),
                pill=_pill(r.get("call") or ""),
                lead=_esc(r.get("leading_signal") or "n/a"),
                hit=_esc(hit_txt),
            )
        )

    tech_rows = []
    for r in df.itertuples():
        tech_rows.append(
            "<tr data-signal='{sig}' data-name='{name}'>"
            "<td class='name'>{name}</td><td>{pill}</td>"
            "<td class='r'>{score}</td><td class='r'>{mom}</td><td class='r'>{yoy}</td>"
            "<td class='r'>{cpi}</td><td class='r'>{wt}</td><td class='r'>{states}</td>"
            "<td>{cov}</td><td>{speed}</td><td class='r'>{r0}</td><td>{track}</td></tr>".format(
                sig=_esc(r.signal),
                name=_esc(r.commodity),
                pill=_pill(getattr(r, "signal_detail", r.signal)),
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

    hit_rows = []
    for r in hits:
        klass = "normal" if r.get("correct") else "warn"
        hit_rows.append(
            "<tr><td>{c}</td><td>{d}</td><td>{call}</td><td class='r'>{chg}</td>"
            "<td><span class='pill {k}'>{v}</span></td></tr>".format(
                c=_esc(r.get("commodity")),
                d=_esc(r.get("decision_month")),
                call=_esc(r.get("call")),
                chg=_esc(r.get("next_retail_monthly_change_pct")),
                k=klass,
                v=_esc(r.get("verdict") or ("Right" if r.get("correct") else "Wrong")),
            )
        )

    rain_rows = []
    rain_end = "n/a"
    if rain is not None and len(rain):
        rain_end = str(rain.iloc[-1]["month"])
        for r in rain.itertuples():
            rain_rows.append(
                f"<tr><td>{_esc(r.month)}</td><td class='r'>{_num(r.rain_mm, 1)}</td>"
                f"<td class='r'>{_num(r.normal_mm, 1)}</td><td class='r'>{_num(r.anomaly_pct, 1, True, '%')}</td></tr>"
            )

    fresh_rows = []
    fallback_notes = []
    for src, row in freshness.items():
        status = "ok" if row.get("ok") else "degraded"
        if row.get("fallback") or row.get("fetch_status") == "fallback_fixture":
            status = "cached / stale"
            fallback_notes.append(f"{src} fell back to cached data.")
        fresh_rows.append(
            f"<tr><td>{_esc(src)}</td><td>{_esc(row.get('last_updated') or 'n/a')}</td>"
            f"<td>{_esc(status)}</td>"
            f"<td class='muted endpoint'>{_endpoint_html(row.get('endpoint'))}</td></tr>"
        )

    rain_caveat = ""
    if rain_end and str(rain_end) < "2026":
        rain_caveat = (
            f"<div class='note'><b>Rainfall caveat.</b> The rainfall series ends in {_esc(rain_end)}. "
            "There is no 2026 rainfall print, so this year's weather cannot be judged.</div>"
        )
    stale_caveat = ""
    if fallback_notes:
        stale_caveat = "<div class='note'><b>Freshness caveat.</b> " + _esc(" ".join(fallback_notes)) + "</div>"

    chart_payload = {
        "calls": [
            {
                "name": r.get("commodity"),
                "call": r.get("call"),
                "mom2": r.get("wholesale_2m_momentum_pct"),
                "retail": r.get("retail_mom_prev_pct"),
                "hit": r.get("commodity_hit_rate_next_release_pct"),
            }
            for r in calls
        ],
        "per": [{"name": r.get("commodity"), "hit": r.get("next_release_hit_rate_pct")} for r in per],
        "commodities": df.commodity.tolist(),
        "scores": [None if pd.isna(x) else round(float(x), 3) for x in df.pressure_score],
        "signals": df.signal.tolist(),
        "cpi": [None if pd.isna(x) else round(float(x), 2) for x in df.cpi_yoy_pct],
    }

    explainer_html = "".join(
        f"<p><b>{_esc(k.replace('_', ' '))}:</b> {_esc(v)}</p>" for k, v in explainers.items()
    )
    bullets = "".join(f"<li>{_esc(b)}</li>" for b in (layer4.get("analyst_bullets") or []))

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
      <div class="kpi warn"><b class="num">{len([c for c in calls if c.get('call')=='Likely pricier next'])}</b><span>Likely pricier next</span></div>
      <div class="kpi normal"><b class="num">{len([c for c in calls if c.get('call')=='Likely to cool off next'])}</b><span>Likely to cool off next</span></div>
      <div class="kpi watch"><b class="num">{len([c for c in calls if c.get('call')=='Mixed'])}</b><span>Mixed / watch</span></div>
      <div class="kpi"><b class="num">{_esc(overall.get('hit_rate_pct') if overall.get('hit_rate_pct') is not None else 'n/a')}%</b><span>Past calls that were right · {overall.get('correct', 'n/a')} of {overall.get('calls', 'n/a')}</span></div>
    </div>
    {"<div class='note'><b>Month-to-date notice.</b> The latest mandi month is a partial snapshot, not a closed month.</div>" if summary.get("mandi_latest_is_month_to_date") else ""}
    {stale_caveat}
    {rain_caveat}
    <p class="swipe-hint">Swipe the tables sideways to see every column.</p>
    <div class="table-scroll">
    <table id="call-table">
      <thead><tr><th>Food</th><th>What's likely next</th><th>Leading signal</th><th class="r">This food's past hit rate</th></tr></thead>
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
        <div class="chart" id="chart-trends"></div>
        <p class="takeaway">Each food is placed by its two-month wholesale move and last month's shop-price change. Calls are made only when both point the same way.</p>
      </div>
      <div>
        <div class="chart" id="chart-yoy"></div>
        <p class="takeaway">This chart shows which foods still cost more or less at the shop than a year ago, even if this month's call is about the next move.</p>
      </div>
      <div class="fallback">
        <p class="muted">Static fallback if interactive charts cannot load.</p>
        {"<img src='early_warning.png' alt='Shop and wholesale price comparison'/>" if (out_dir / "early_warning.png").exists() else ""}
        {"<img src='score_drivers.png' alt='What is pushing each food price'/>" if (out_dir / "score_drivers.png").exists() else ""}
      </div>
    </div>
  </section>

  <section id="track">
    <h2>If this process ran in the past, would it have been right?</h2>
    <p>{_esc(layer3.get('summary'))}</p>
    <p>{_esc(layer3.get('examples'))}</p>
    <p>{_esc(layer3.get('limits'))}</p>
    <p class="muted">Walk-forward window: {_esc(span.get('first_decision_month'))} to {_esc(span.get('last_decision_month'))}.
    Directional calls: {_esc(overall.get('correct'))} right of {_esc(overall.get('calls'))}
    ({_esc(overall.get('hit_rate_pct'))}%). Always saying pricier would have been right {_esc(overall.get('baseline_always_pricier_pct'))}% of the time.
    Pricier calls: {_esc(overall.get('pricier_correct'))} of {_esc(overall.get('pricier_calls'))} ({_esc(overall.get('pricier_hit_rate_pct'))}%).
    Cool-off calls: {_esc(overall.get('cheaper_correct'))} of {_esc(overall.get('cheaper_calls'))} ({_esc(overall.get('cheaper_hit_rate_pct'))}%).</p>
    <div class="chart" id="chart-hit"></div>
    <p class="takeaway">Foods higher on this chart had a better past hit rate when the rule made a directional call.</p>
    <h2 style="margin-top:24px">Past hits and misses</h2>
    <div class="table-scroll">
    <table>
      <thead><tr><th>Food</th><th>Decision month</th><th>What the rule called</th><th class="r">What shops did next (%)</th><th>Right or wrong</th></tr></thead>
      <tbody>{''.join(hit_rows) or "<tr><td colspan='5'>n/a</td></tr>"}</tbody>
    </table>
    </div>
  </section>

  <section id="under">
    <h2>Under the hood</h2>
    <p>These notes explain the technical measures in plain English before the full tables.</p>
    {explainer_html}
    <ul>{bullets}</ul>
    <p class="muted">Official food inflation last printed at {_esc(na(food['inflation'], 2, suf='%') if food else 'n/a')}; all-items {_esc(na(gen['inflation'], 2, suf='%') if gen else 'n/a')}.
    {counts['total']} foods tracked. Missing values are n/a.</p>
    <div class="toolbar">
      <input id="q" type="search" placeholder="Search commodity"/>
      <select id="sigf">
        <option value="">All signals</option>
        <option>WARNING</option><option>WATCH</option><option>EASING</option><option>INSUFFICIENT DATA</option>
      </select>
    </div>
    <div class="table-scroll">
    <table id="score-table">
      <thead><tr>
        <th data-k="0">Commodity</th><th data-k="1">Signal</th><th class="r" data-k="2">Pressure score</th>
        <th class="r" data-k="3">Wholesale vs last month</th><th class="r" data-k="4">Wholesale vs a year ago</th>
        <th class="r" data-k="5">Shop price vs a year ago</th><th class="r" data-k="6">Basket share</th>
        <th class="r" data-k="7">States</th><th data-k="8">Coverage</th><th data-k="9">Speed</th>
        <th class="r" data-k="10">Same-month link</th><th data-k="11">Tracking</th>
      </tr></thead>
      <tbody>{''.join(tech_rows)}</tbody>
    </table>
    </div>
    <details class="drawer">
      <summary>Rainfall context</summary>
      <div class="table-scroll">
      <table>
        <thead><tr><th>Month</th><th class="r">Rain mm</th><th class="r">Normal mm</th><th class="r">Vs normal</th></tr></thead>
        <tbody>{''.join(rain_rows) or "<tr><td colspan='4'>n/a</td></tr>"}</tbody>
      </table>
      </div>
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
  const color = s => s === 'Likely pricier next' ? '#b42318' : s === 'Likely to cool off next' ? '#1f7a4d' : '#b45309';
  const narrow = window.innerWidth < 700;
  const fontSize = narrow ? 11 : 12;
  Plotly.newPlot('chart-trends', [{{
    type:'scatter', mode:'markers+text',
    x: DATA.calls.map(d => d.mom2), y: DATA.calls.map(d => d.retail),
    text: DATA.calls.map(d => d.name), textposition:'top center',
    marker: {{size: 11, color: DATA.calls.map(d => color(d.call))}},
    hovertemplate: '%{{text}}<br>wholesale two-month %{{x:.1f}}%<br>last shop move %{{y:.2f}}%<extra></extra>'
  }}], {{
    margin: {{l: 48, r: 18, t: 48, b: 52}},
    title: {json.dumps(titles.get('trends') or 'Wholesale moves vs shop-price moves')},
    paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis: {{title: 'Wholesale change over the last two months (%)', zeroline: true, gridcolor: '#eee'}},
    yaxis: {{title: 'Shop-price change last month (%)', zeroline: true, gridcolor: '#eee'}},
    font: {{family: 'IBM Plex Sans', size: fontSize}},
    height: narrow ? 420 : 460
  }}, {{displayModeBar: false, responsive: true}});
  const yoy = DATA.commodities.map((c,i) => ({{c, v: DATA.cpi[i]}})).filter(d => d.v !== null);
  yoy.sort((a,b) => a.v - b.v);
  Plotly.newPlot('chart-yoy', [{{
    type:'bar', orientation:'h', y: yoy.map(d => d.c), x: yoy.map(d => d.v),
    marker: {{color: yoy.map(d => d.v >= 0 ? '#b42318' : '#1f7a4d')}},
    hovertemplate: '%{{y}} %{{x:.1f}}%<extra></extra>'
  }}], {{
    margin: {{l: 8, r: 18, t: 48, b: 52}},
    title: 'How shop prices compare with a year ago',
    paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis: {{title: 'Change vs a year ago (%)', gridcolor: '#eee'}}, yaxis: {{automargin: true}},
    font: {{family: 'IBM Plex Sans', size: fontSize}},
    height: narrow ? 560 : 520
  }}, {{displayModeBar: false, responsive: true}});
  const hits = DATA.per.filter(d => d.hit !== null && d.hit !== undefined).sort((a,b) => a.hit - b.hit);
  Plotly.newPlot('chart-hit', [{{
    type:'bar', orientation:'h', y: hits.map(d => d.name), x: hits.map(d => d.hit),
    marker: {{color: '#1f4e79'}},
    hovertemplate: '%{{y}} %{{x:.1f}}% right<extra></extra>'
  }}], {{
    margin: {{l: 8, r: 18, t: 48, b: 52}},
    title: {json.dumps(titles.get('track_record') or "How often each food's calls were right")},
    paper_bgcolor:'#fff', plot_bgcolor:'#fff',
    xaxis: {{title: 'Share of past directional calls that were right (%)', range: [0, 100], gridcolor: '#eee'}},
    yaxis: {{automargin: true}},
    font: {{family: 'IBM Plex Sans', size: fontSize}},
    height: narrow ? 560 : 520
  }}, {{displayModeBar: false, responsive: true}});
}}
if (document.readyState === 'loading') {{
  document.addEventListener('DOMContentLoaded', () => setTimeout(drawCharts, 50));
}} else {{
  setTimeout(drawCharts, 50);
}}
window.addEventListener('load', () => setTimeout(drawCharts, 50));
function applyFilter() {{
  const q = document.getElementById('q').value.toLowerCase();
  const sig = document.getElementById('sigf').value;
  document.querySelectorAll('#score-table tbody tr').forEach(tr => {{
    const okQ = !q || tr.dataset.name.toLowerCase().includes(q);
    const okS = !sig || tr.dataset.signal === sig;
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
