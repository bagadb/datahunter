"""Progressive-depth, three-pillar commentary.

Python computes every call, hit rate, and figure. The LLM only writes narrative
copy grounded on those lists. Failed validation falls back to deterministic copy.

Each product is written as four focused LLM calls so every prompt stays well
under the hosted 8B context window.
"""
from __future__ import annotations

import json
import re
from typing import Any

from engine.analytics.helpers import json_safe

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]+")
REPR_MARKERS = ("[{'", '[{"', "{'", '{"', "': '", '": "', "': \"", '": \'')
DICT_LITERAL_RE = re.compile(r"(?::\s*|,\s*|\[\s*)(None|True|False)\b")

FOOD_BANNED = (
    "yoy", "mom", "cpi", "momentum", "backtest", "baseline", "z-score", "z score",
    "pressure score", "base effect",
)
TRADE_BANNED = ("yoy", "mom", "z-score", "z score", "backtest")

SECTIONS = ("headline_layer1", "layer2", "layer3", "layer4")
MAX_PROMPT_CHARS = 8000
CHART_KEYS = ("calls", "trends", "track_record")


def strip_model_text(text: str) -> str:
    cleaned = THINK_RE.sub("", text or "")
    cleaned = cleaned.replace("```json", "").replace("```", "")
    return cleaned.strip()


def ensure_punct(text: str) -> str:
    value = (text or "").strip()
    if not value:
        return value
    if value[-1] not in ".!?":
        value += "."
    return value


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def product_kind(evidence: dict) -> str:
    product = str(evidence.get("product") or "")
    if product == "trade_intelligence":
        return "trade_intelligence"
    return "food_intelligence"


def _food_groups(evidence: dict) -> dict[str, list[str]]:
    today = ((evidence.get("backtest") or {}).get("today") or {})
    groups = today.get("groups") or {}
    if groups:
        return {
            "Likely pricier next": list(groups.get("Likely pricier next") or []),
            "Likely to cool off next": list(groups.get("Likely to cool off next") or []),
            "Mixed": list(groups.get("Mixed") or groups.get("Mixed / watch") or []),
        }
    calls = today.get("calls") or evidence.get("forward_calls") or []
    out = {"Likely pricier next": [], "Likely to cool off next": [], "Mixed": []}
    for row in calls:
        label = row.get("call") or ""
        name = row.get("commodity") or row.get("port")
        if not name:
            continue
        if "pricier" in label:
            out["Likely pricier next"].append(name)
        elif "cool" in label:
            out["Likely to cool off next"].append(name)
        else:
            out["Mixed"].append(name)
    return out


def _trade_groups(evidence: dict) -> dict[str, list[str]]:
    calls = ((evidence.get("backtest") or {}).get("today") or {}).get("calls") or evidence.get("forward_calls") or []
    out = {
        "Likely more congested / delays next": [],
        "Likely easing / normal": [],
        "Watch / mixed": [],
    }
    for row in calls:
        label = row.get("call") or "Watch / mixed"
        name = row.get("port") or row.get("commodity")
        if not name:
            continue
        if label not in out:
            label = "Watch / mixed"
        out[label].append(name)
    return out


def _join(names: list[str], n: int = 3) -> str:
    items = [str(x) for x in names if x][:n]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f" and {items[-1]}"


def _short_food(name: str) -> str:
    mapping = {
        "Tur/Arhar (whole)": "tur dal",
        "Chana (whole)": "chana",
        "Chana dal": "chana dal",
        "Masur (whole)": "masur",
        "Urad (whole)": "urad",
        "Moong (whole)": "moong",
        "Ginger (green)": "ginger",
        "Mustard oil": "mustard oil",
        "Green chilli": "green chilli",
        "Dry chillies": "dry chillies",
    }
    return mapping.get(name, name.split("(")[0].strip().lower() if name else name)


def _today_calls(evidence: dict) -> list[dict]:
    return list(((evidence.get("backtest") or {}).get("today") or {}).get("calls") or evidence.get("forward_calls") or [])


def fallback_food_copy(evidence: dict) -> dict[str, Any]:
    groups = _food_groups(evidence)
    up = groups["Likely pricier next"]
    down = groups["Likely to cool off next"]
    mixed = groups["Mixed"]
    up_s = _join([_short_food(x) for x in up], 3) or "some staples"
    down_s = _join([_short_food(x) for x in down], 2)
    onion_mixed = any(x.lower() == "onion" for x in mixed)
    headline_bits = []
    if up:
        headline_bits.append(f"{_join([_short_food(x).title() for x in up], 3)} pricier next")
    if down:
        headline_bits.append(f"{_short_food(down[0])} cheaper")
    if onion_mixed:
        headline_bits.append("onions mixed")
    headline = "; ".join(headline_bits) if headline_bits else "Food prices look mixed next"
    words = headline.split()
    if len(words) > 11:
        headline = " ".join(words[:11])
    if len(headline.split()) < 6:
        headline = (headline + " for shoppers next").strip()

    onion_row = next((c for c in _today_calls(evidence) if c.get("commodity") == "Onion"), None)
    onion_retail = None if not onion_row else onion_row.get("retail_yoy_prev_pct")
    layer1 = (
        f"{up_s.capitalize()} {'is' if len(up) == 1 else 'are'} likely to get pricier at shops next. "
        + (f"{down_s.capitalize()} {'is' if len(down) == 1 else 'are'} likely to cool off next. " if down else "")
        + (
            f"Onions are mixed for now"
            + (f", but shop prices were still {onion_retail}% higher than a year ago" if onion_retail is not None else "")
            + ". "
            if onion_mixed
            else (f"{_join([_short_food(x) for x in mixed], 2).capitalize()} look mixed, so there is no clear next move. " if mixed else "")
        )
    )
    layer1 = ensure_punct(" ".join(layer1.split()))

    why = (
        "Each call looks at how wholesale prices moved over the last two months and how shop prices moved last month. "
        "If both point up, the food is likely pricier next; if both point down, it is likely to cool off. "
    )
    if onion_mixed and onion_row:
        why += (
            f"Onions disagree: wholesale moved {_fmt_num(onion_row.get('wholesale_2m_momentum_pct'))}% over two months, "
            f"while shop onion prices changed {_fmt_num(onion_row.get('retail_mom_prev_pct'))}% last month, so the call stays mixed."
        )
    else:
        why += "When the two sides disagree, or wholesale barely moved, the call stays mixed."
    why = ensure_punct(why)

    rain_note = evidence.get("rainfall_note") or "Rainfall records end in December 2025, so this year's weather cannot be judged."
    business = ensure_punct(
        "Restaurants and dhabas feel rice, dal and oil first, and packaged-food makers watch sugar, spices and wheat. "
        + rain_note
    )

    overall = ((evidence.get("backtest") or {}).get("overall") or {}).get("next_release") or {}
    mixed_chk = (evidence.get("backtest") or {}).get("mixed_months_check") or {}
    examples = (evidence.get("backtest") or {}).get("examples") or []
    misses = (evidence.get("backtest") or {}).get("biggest_misses") or []
    hit = next((e for e in examples if e.get("correct")), examples[0] if examples else None)
    miss = next((e for e in examples if e.get("correct") is False), misses[0] if misses else None)
    summary = (
        f"On past months, the rule was right {overall.get('correct', 'n/a')} of {overall.get('calls', 'n/a')} times "
        f"({overall.get('hit_rate_pct', 'n/a')}%). Always saying pricier would have been right "
        f"{overall.get('baseline_always_pricier_pct', 'n/a')}% of the time."
    )
    example_txt = ""
    if hit:
        example_txt += (
            f"{hit.get('commodity')} in {hit.get('decision_month')} was called '{hit.get('call')}' and shop prices then changed "
            f"{hit.get('next_retail_monthly_change_pct')}%, which was right. "
        )
    if miss:
        example_txt += (
            f"{miss.get('commodity')} in {miss.get('decision_month')} was called '{miss.get('call')}' but shop prices then changed "
            f"{miss.get('next_retail_monthly_change_pct')}%, which was a miss."
        )
    if not example_txt:
        example_txt = "Past hits and misses are listed in the track-record table."
    limits = (
        f"On months it called, the rule matched simply repeating last month's shop-price move "
        f"({overall.get('baseline_repeat_last_retail_move_pct', 'n/a')}%). "
        f"In mixed months that simple guess was right only {mixed_chk.get('repeat_last_retail_move_hit_pct_in_mixed', 'n/a')}% of the time, "
        "so the useful part is knowing when the recent trend can be trusted."
    )
    return {
        "headline": headline,
        "layer1_whats_coming": layer1,
        "layer2_why_and_business": {"why": why, "business": business},
        "layer3_track_record": {
            "summary": ensure_punct(summary),
            "examples": ensure_punct(example_txt),
            "limits": ensure_punct(limits),
        },
        "layer4_technical": {
            "chart_titles": {
                "calls": "What could get pricier or cheaper next",
                "trends": "Wholesale moves vs shop-price moves",
                "track_record": "How often each food's calls were right",
            },
            "explainers": {
                "cpi_yoy": "CPI YoY is how much a shop price changed compared with the same month a year ago.",
                "retail_monthly_change": "The retail monthly change is how much shop prices moved from one month to the next.",
                "wholesale_momentum": "Two-month wholesale momentum adds this month's mandi price change to last month's change.",
                "pressure_score": "The pressure score weights a food's basket share by this month's wholesale move and by whether yearly wholesale inflation sped up or slowed.",
                "hit_rate": "The hit rate is the share of past directional calls that matched the next shop-price move.",
                "z_score": "A z-score would compare today's move with a usual seasonal swing; this report does not use a z-score.",
            },
            "analyst_bullets": _food_analyst_bullets(evidence),
        },
    }


def _food_analyst_bullets(evidence: dict) -> list[str]:
    calls = _today_calls(evidence)
    bullets = []
    for name in ("Rice", "Tomato", "Onion"):
        row = next((c for c in calls if c.get("commodity") == name), None)
        if not row:
            continue
        bullets.append(
            f"{name}: wholesale {_fmt_num(row.get('wholesale_mom_pct'))}% this month and {_fmt_num(row.get('wholesale_mom_prev_pct'))}% last month; "
            f"shop prices changed {_fmt_num(row.get('retail_mom_prev_pct'))}% last month; call {row.get('call')}."
        )
    if len(bullets) < 3:
        bullets.append("Python computed every call and hit rate from the stored wholesale and retail history.")
    return bullets[:3]


def fallback_trade_copy(evidence: dict) -> dict[str, Any]:
    groups = _trade_groups(evidence)
    busy = groups["Likely more congested / delays next"]
    easing = groups["Likely easing / normal"]
    mixed = groups["Watch / mixed"]
    if busy:
        headline = f"{busy[0]} likely more congested next"
    elif easing:
        headline = f"{easing[0]} likely easing next"
    else:
        headline = "Port delays look mixed next"
    if easing and busy:
        headline = f"{busy[0]} delays likely; {easing[0]} easing"
    words = headline.split()
    if len(words) > 11:
        headline = " ".join(words[:11])
    if len(headline.split()) < 6:
        headline = headline + " for cargo next"

    layer1 = (
        (f"{_join(busy, 2)} {'is' if len(busy) == 1 else 'are'} likely to see more congestion or delays next. " if busy else "")
        + (f"{_join(easing, 2)} {'is' if len(easing) == 1 else 'are'} likely to ease. " if easing else "")
        + (f"{_join(mixed, 2)} stay on watch because the queue signal is mixed or thin. " if mixed else "")
        + "For households this shows up as slower delivery of fuel, fertilizer, coal-linked power and imported goods; for shippers it means berth waits and schedule slips."
    )
    why = (
        "Each port call looks at whether the waiting-ship queue grew or shrank since the previous daily print, "
        "and how many ships are already waiting. A rising queue with several ships already waiting points to more delays next."
    )
    business = (
        "Coal and steel monthly prints are context for industrial cargo, but those files currently give only the latest month, "
        "so they are not scored as a monthly forecast. Grid-India is a daily file listing, not a queue history."
    )
    overall = (evidence.get("backtest") or {}).get("overall") or {}
    span = (evidence.get("backtest") or {}).get("backtest_span") or {}
    examples = (evidence.get("backtest") or {}).get("examples") or []
    hit = next((e for e in examples if e.get("correct")), None)
    miss = next((e for e in examples if e.get("correct") is False), None)
    summary = (
        f"On the real daily prints from {span.get('first_date') or 'n/a'} to {span.get('last_date') or 'n/a'}, "
        f"the queue rule was right {overall.get('correct', 'n/a')} of {overall.get('calls', 'n/a')} scored calls "
        f"({overall.get('hit_rate_pct', 'n/a')}%)."
    )
    example_txt = ""
    if hit:
        example_txt += (
            f"{str(hit.get('port')).title()} on {hit.get('decision_date')} was called '{hit.get('call')}' and the next queue moved that way, which was right. "
        )
    if miss:
        example_txt += (
            f"{str(miss.get('port')).title()} on {miss.get('decision_date')} was called '{miss.get('call')}' but the next queue did not follow, which was a miss."
        )
    if not example_txt:
        example_txt = "There are not yet enough next-day pairs to show a hit and a miss."
    limits = (
        f"The scored window has {overall.get('calls', 0)} next-day pairs. "
        "That is a short real sample, so the hit rate is a first check and will grow as daily snapshots accumulate."
    )
    return {
        "headline": headline,
        "layer1_whats_coming": ensure_punct(" ".join(layer1.split())),
        "layer2_why_and_business": {"why": ensure_punct(why), "business": ensure_punct(business)},
        "layer3_track_record": {
            "summary": ensure_punct(summary),
            "examples": ensure_punct(example_txt),
            "limits": ensure_punct(limits),
        },
        "layer4_technical": {
            "chart_titles": {
                "calls": "Which ports look busier or quieter next",
                "trends": "How many ships are waiting at each port",
                "track_record": "How often each port's queue calls were right",
            },
            "explainers": {
                "port_pulse": "Port Pulse is a score from 0 to 100 that rises when cargo is moving and falls when queues or berths look tight.",
                "turnaround": "Turnaround or berth wait is how long ships sit before or during loading; a longer wait usually means more delay.",
                "anchorage": "Anchorage is the count of ships waiting outside the berths.",
                "hit_rate": "The hit rate is the share of past queue calls that matched the next day's queue move.",
                "z_score": "A z-score would compare today's queue with a usual range; this report does not use a z-score.",
            },
            "analyst_bullets": _trade_analyst_bullets(evidence),
        },
    }


def _trade_analyst_bullets(evidence: dict) -> list[str]:
    calls = _today_calls(evidence)
    bullets = []
    for row in calls[:3]:
        bullets.append(f"{row.get('port')}: {row.get('call')}; {row.get('leading_signal')}.")
    while len(bullets) < 3:
        bullets.append("Missing port metrics stay n/a and are never filled.")
    return bullets[:3]


def fallback_copy(evidence: dict) -> dict[str, Any]:
    if product_kind(evidence) == "trade_intelligence":
        return fallback_trade_copy(evidence)
    return fallback_food_copy(evidence)


def fact_sheet(evidence: dict) -> str:
    """Compact JSON for debugging. LLM prompts never dump the full evidence blob."""
    compact = {
        "product": evidence.get("product"),
        "run_date": evidence.get("run_date"),
        "headline": evidence.get("headline"),
    }
    return json.dumps(json_safe(compact), indent=2, ensure_ascii=False)


def _call_list_text(evidence: dict) -> str:
    if product_kind(evidence) == "trade_intelligence":
        groups = _trade_groups(evidence)
        labels = (
            ("Likely pricier / congested", groups["Likely more congested / delays next"]),
            ("Likely cooling / easing", groups["Likely easing / normal"]),
            ("Mixed / watch", groups["Watch / mixed"]),
        )
    else:
        groups = _food_groups(evidence)
        labels = (
            ("Likely pricier / congested", groups["Likely pricier next"]),
            ("Likely cooling / easing", groups["Likely to cool off next"]),
            ("Mixed / watch", groups["Mixed"]),
        )
    return "\n".join(f"{label}: {', '.join(names) or 'none'}" for label, names in labels)


def _fmt_num(value: Any) -> str:
    if value is None or value == "":
        return "n/a"
    try:
        if value != value:  # NaN
            return "n/a"
    except Exception:
        pass
    text = str(value)
    if text.lower() in {"none", "nan", "nat"}:
        return "n/a"
    return text


def _freshness_caveats(evidence: dict) -> str:
    freshness = evidence.get("freshness") or {}
    lines = []
    for name, row in freshness.items():
        if not isinstance(row, dict):
            continue
        stale = bool(row.get("stale") or row.get("fallback") or row.get("ok") is False)
        if not stale:
            continue
        status = "fallback/stale" if row.get("fallback") or row.get("stale") else "degraded"
        lines.append(f"{name} {row.get('last_updated') or 'n/a'} ({status})")
    if evidence.get("mandi_latest_is_month_to_date"):
        lines.append("Latest wholesale month is still month-to-date.")
    rain = evidence.get("rainfall_note")
    if rain:
        lines.append(str(rain))
    return "\n".join(lines) if lines else "No stale-source caveat beyond the usual missing-value rule."


def _headline_figures(evidence: dict) -> str:
    lines = [f"Run date: {evidence.get('run_date') or 'n/a'}"]
    if evidence.get("headline"):
        lines.append(f"Board headline: {evidence.get('headline')}")
    if product_kind(evidence) == "trade_intelligence":
        if evidence.get("pulse_index") is not None:
            lines.append(f"Port Pulse: {evidence.get('pulse_index')}")
        for row in _today_calls(evidence):
            lines.append(
                f"{row.get('port')}: {row.get('call')}; {row.get('leading_signal') or 'n/a'}"
            )
    else:
        onion = next((c for c in _today_calls(evidence) if c.get("commodity") == "Onion"), None)
        if onion and onion.get("retail_yoy_prev_pct") is not None:
            lines.append(f"Onion shop prices vs a year ago: {onion.get('retail_yoy_prev_pct')}%")
        food = None
        for row in evidence.get("cpi_headline") or []:
            if row.get("code") == "01.1":
                food = row.get("inflation")
                break
        if food is not None:
            lines.append(f"Latest official food inflation: {food}%")
    return "\n".join(lines)


def _leading_trend_summary(evidence: dict) -> str:
    lines = []
    rule = ((evidence.get("backtest") or {}).get("rule") or {}).get("plain")
    if rule:
        lines.append(f"Rule in plain words: {rule}")
    if product_kind(evidence) == "trade_intelligence":
        for row in _today_calls(evidence):
            lines.append(f"{row.get('port')}: {row.get('leading_signal') or 'n/a'}; call {row.get('call')}")
        context = ((evidence.get("backtest") or {}).get("context") or {})
        if context:
            lines.append(
                "Context months: coal {coal}, steel {steel}, grid file {grid}.".format(
                    coal=context.get("coal_month") or "n/a",
                    steel=context.get("steel_month") or "n/a",
                    grid=context.get("grid_file") or "n/a",
                )
            )
    else:
        onion = next((c for c in _today_calls(evidence) if c.get("commodity") == "Onion"), None)
        if onion:
            lines.append(
                "Onion: wholesale two-month move {m}%; last shop-price monthly change {r}%; call {c}.".format(
                    m=_fmt_num(onion.get("wholesale_2m_momentum_pct")),
                    r=_fmt_num(onion.get("retail_mom_prev_pct")),
                    c=onion.get("call") or "n/a",
                )
            )
        groups = _food_groups(evidence)
        wanted = (groups["Likely pricier next"][:3] + groups["Likely to cool off next"][:2])
        by_name = {c.get("commodity"): c for c in _today_calls(evidence)}
        for name in wanted:
            row = by_name.get(name) or {}
            lines.append(f"{name}: {row.get('leading_signal') or 'n/a'}; call {row.get('call') or 'n/a'}")
    return "\n".join(lines) if lines else "No leading-trend rows are available."


def format_example_sentences(evidence: dict) -> list[str]:
    """Turn 2-4 backtest rows into plain-English sentences. Never emit Python reprs."""
    backtest = evidence.get("backtest") or {}
    rows: list[dict] = []
    for row in list(backtest.get("examples") or []) + list(backtest.get("biggest_misses") or []):
        if isinstance(row, dict) and row not in rows:
            rows.append(row)
        if len(rows) >= 4:
            break
    sentences = []
    trade = product_kind(evidence) == "trade_intelligence"
    for row in rows[:4]:
        if trade:
            port = str(row.get("port") or "port").title()
            date = row.get("decision_date") or "n/a"
            call = row.get("call") or "n/a"
            if row.get("correct"):
                sentences.append(
                    f"{port} on {date} was called '{call}' and the next queue moved that way, which was right."
                )
            else:
                sentences.append(
                    f"{port} on {date} was called '{call}' but the next queue did not follow, which was a miss."
                )
        else:
            name = row.get("commodity") or "food"
            month = row.get("decision_month") or "n/a"
            call = row.get("call") or "n/a"
            change = _fmt_num(row.get("next_retail_monthly_change_pct"))
            if row.get("correct"):
                sentences.append(
                    f"{name} in {month} was called '{call}' and shop prices then changed {change}%, which was right."
                )
            else:
                sentences.append(
                    f"{name} in {month} was called '{call}' but shop prices then changed {change}%, which was a miss."
                )
    return sentences


def _track_record_stats(evidence: dict) -> str:
    backtest = evidence.get("backtest") or {}
    span = backtest.get("backtest_span") or {}
    lines = []
    if product_kind(evidence) == "trade_intelligence":
        overall = backtest.get("overall") or {}
        lines.append(f"Date span: {span.get('first_date') or 'n/a'} to {span.get('last_date') or 'n/a'}")
        lines.append(
            f"Scored calls: {overall.get('correct', 'n/a')} right of {overall.get('calls', 'n/a')} "
            f"({overall.get('hit_rate_pct', 'n/a')}%)"
        )
        if overall.get("note"):
            lines.append(str(overall.get("note")))
    else:
        overall = (backtest.get("overall") or {}).get("next_release") or {}
        mixed = backtest.get("mixed_months_check") or {}
        lines.append(
            f"Decision months: {span.get('first_decision_month') or 'n/a'} to {span.get('last_decision_month') or 'n/a'}"
        )
        lines.append(
            f"Directional calls: {overall.get('correct', 'n/a')} right of {overall.get('calls', 'n/a')} "
            f"({overall.get('hit_rate_pct', 'n/a')}%)"
        )
        lines.append(f"Always saying pricier: {overall.get('baseline_always_pricier_pct', 'n/a')}%")
        lines.append(
            f"Repeat last shop-price move: {overall.get('baseline_repeat_last_retail_move_pct', 'n/a')}%"
        )
        lines.append(
            f"In mixed months, repeating last shop move was right "
            f"{mixed.get('repeat_last_retail_move_hit_pct_in_mixed', 'n/a')}% of the time"
        )
    sentences = format_example_sentences(evidence)
    lines.append("Past hit/miss sentences (rewrite in plain English; never copy as a list or dict):")
    if sentences:
        lines.extend(f"- {s}" for s in sentences)
    else:
        lines.append("- There are not yet enough scored examples to quote a hit and a miss.")
    return "\n".join(lines)


def historical_backtest_dates(evidence: dict) -> set[str]:
    """Past example dates/months that Layer 4 must not treat as today's figures."""
    backtest = evidence.get("backtest") or {}
    today_dates = {str(evidence.get("run_date") or "")}
    today = (evidence.get("backtest") or {}).get("today") or {}
    for key in ("decision_date", "wholesale_month", "latest_retail_cpi_month"):
        if today.get(key):
            today_dates.add(str(today.get(key)))
    if evidence.get("mandi_latest_month"):
        today_dates.add(str(evidence.get("mandi_latest_month")))
    if evidence.get("cpi_latest_month"):
        today_dates.add(str(evidence.get("cpi_latest_month")))
    for row in _today_calls(evidence):
        if row.get("obs_date"):
            today_dates.add(str(row.get("obs_date")))
    found: set[str] = set()
    for key in ("examples", "biggest_misses", "hits_and_misses", "recent_hits"):
        for row in backtest.get(key) or []:
            if not isinstance(row, dict):
                continue
            for field in ("decision_date", "next_date", "decision_month", "next_retail_release_month"):
                value = row.get(field)
                if value:
                    found.add(str(value))
    return {d for d in found if d and d not in today_dates}


def _today_metrics_text(evidence: dict) -> str:
    lines = [
        f"TODAY'S DATE: {evidence.get('run_date') or 'n/a'}",
        "Use ONLY the current-date metrics below. Do not mention any earlier backtest date or example row.",
    ]
    if product_kind(evidence) == "trade_intelligence":
        if evidence.get("pulse_index") is not None:
            lines.append(f"Port Pulse today: {evidence.get('pulse_index')}")
        for row in _today_calls(evidence):
            lines.append(
                f"{row.get('port')} as of {row.get('obs_date') or evidence.get('run_date')}: "
                f"{row.get('leading_signal') or 'n/a'}; call {row.get('call')}; status {row.get('status') or 'n/a'}"
            )
        for port in evidence.get("ports") or []:
            lines.append(
                f"{port.get('port')} board: cargo {_fmt_num(port.get('cargo_t'))} t; "
                f"ships waiting {_fmt_num(port.get('anchorage'))}; status {port.get('status') or 'n/a'}"
            )
    else:
        today = ((evidence.get("backtest") or {}).get("today") or {})
        lines.append(f"Wholesale month: {today.get('wholesale_month') or evidence.get('mandi_latest_month') or 'n/a'}")
        lines.append(f"Latest retail month: {today.get('latest_retail_cpi_month') or evidence.get('cpi_latest_month') or 'n/a'}")
        for row in _today_calls(evidence):
            lines.append(
                f"{row.get('commodity')}: wholesale {_fmt_num(row.get('wholesale_mom_pct'))}% this month and "
                f"{_fmt_num(row.get('wholesale_mom_prev_pct'))}% last month; two-month wholesale "
                f"{_fmt_num(row.get('wholesale_2m_momentum_pct'))}%; shop prices changed "
                f"{_fmt_num(row.get('retail_mom_prev_pct'))}% last month; call {row.get('call')}"
            )
    return "\n".join(lines)


def system_prompt(product: str, section: str | None = None) -> str:
    trade = product == "trade_intelligence"
    base = (
        "You write for Data Hunter, an Indian port-and-trade report for ordinary people. "
        if trade
        else "You write for Data Hunter, an Indian food-price report for ordinary people. "
    )
    base += (
        "Voice: friendly morning newsletter at the top, clear analyst prose at the bottom. "
        "Hard rules: Use ONLY numbers in the FACTS, copied exactly. Never invent numbers, causes, or events. "
        "Write plain English sentences. Never output Python or JSON lists/dicts as prose. "
        "Output valid JSON only, no markdown fences."
    )
    extras = {
        "headline_layer1": (
            " This call writes only the headline and layer 1. Copy every call direction exactly. Say likely, never will."
        ),
        "layer2": (
            " This call writes only layer 2 and short chart captions. No jargon in layer 2."
        ),
        "layer3": (
            " This call writes only the historical track record. Mention one past miss. "
            "The examples field must be plain English sentences, never a list or dict."
        ),
        "layer4": (
            " This call writes only metric explainers and analyst bullets from TODAY's metrics. "
            "Never cite a past backtest date as if it were today."
        ),
    }
    return base + extras.get(section or "", "")


def _section_keys(product: str, section: str) -> str:
    trade = product == "trade_intelligence"
    if section == "headline_layer1":
        if trade:
            return """{
 "headline": "forward-looking, 6-12 words, names ports likely to get more congested or ease next, no jargon",
 "layer1_whats_coming": "3 short sentences: household/consumer impact first, then business/shipping impact"
}"""
        return """{
 "headline": "forward-looking, 6-12 words, names foods likely to get pricier or cheaper next, no jargon",
 "layer1_whats_coming": "3 short sentences: everyday household grocery impact first"
}"""
    if section == "layer2":
        if trade:
            return """{
 "layer2_why": "plain words: vessel queue, berth wait, cargo",
 "layer2_business": "what it means for shippers, industry, and households",
 "chart_captions": {"calls": "short title under 12 words", "trends": "short title under 12 words", "track_record": "short title under 12 words"}
}"""
        return """{
 "layer2_why": "leading trends in plain words; mention onions disagreement if onions are mixed",
 "layer2_business": "restaurants, traders, packaged-food makers; rainfall records end in Dec 2025",
 "chart_captions": {"calls": "short clean title under 12 words", "trends": "short clean title under 12 words", "track_record": "short clean title under 12 words"}
}"""
    if section == "layer3":
        if trade:
            return """{
 "layer3_track_record": "how often the rule was right, with the exact date span and sample size",
 "layer3_examples": "one or two plain-English sentences: a past hit and a past miss. Never a list or dict.",
 "layer3_limits": "honest limits of the short real window"
}"""
        return """{
 "layer3_track_record": "how often the rule was right vs always saying pricier",
 "layer3_examples": "plain-English sentences: one past correct call and one past miss, with month/year and numbers. Never a list or dict.",
 "layer3_limits": "honest limits"
}"""
    if trade:
        return """{
 "metric_explainers": {"port_pulse": "one plain sentence", "turnaround": "one plain sentence", "anchorage": "one plain sentence", "hit_rate": "one plain sentence"},
 "analyst_bullets": ["today's exact numbers", "today's exact numbers", "today's exact numbers"]
}"""
    return """{
 "metric_explainers": {"retail_monthly_change": "one plain sentence", "wholesale_momentum": "one plain sentence", "hit_rate": "one plain sentence"},
 "analyst_bullets": ["today's exact numbers", "today's exact numbers", "today's exact numbers"]
}"""


def section_user_prompt(evidence: dict, section: str) -> str:
    product = product_kind(evidence)
    if section == "headline_layer1":
        facts = (
            "CALL LIST - copy the direction exactly:\n"
            + _call_list_text(evidence)
            + "\n\nTODAY'S HEADLINE FIGURES:\n"
            + _headline_figures(evidence)
        )
    elif section == "layer2":
        facts = (
            "TODAY'S LEADING TRENDS:\n"
            + _leading_trend_summary(evidence)
            + "\n\nFRESHNESS CAVEATS:\n"
            + _freshness_caveats(evidence)
            + "\n\nCHART KEYS: calls, trends, track_record"
        )
    elif section == "layer3":
        facts = "COMPACT TRACK RECORD:\n" + _track_record_stats(evidence)
    elif section == "layer4":
        facts = "TODAY'S CURRENT-DATE METRICS ONLY:\n" + _today_metrics_text(evidence)
    else:
        raise ValueError(f"unknown commentary section: {section}")
    return (
        "FACTS (Python-computed; copy numbers and call directions exactly):\n"
        + facts
        + "\n\nWrite JSON with exactly these keys:\n"
        + _section_keys(product, section)
        + "\nReturn only the JSON. Use plain English sentences, never a Python list or dict as a prose value."
    )


def section_prompt_text(evidence: dict, section: str) -> str:
    product = product_kind(evidence)
    return system_prompt(product, section) + "\n\n" + section_user_prompt(evidence, section)


def all_section_prompts(evidence: dict) -> dict[str, str]:
    return {section: section_prompt_text(evidence, section) for section in SECTIONS}


def user_prompt(evidence: dict) -> str:
    """Legacy helper: concatenated compact section prompts, never the full evidence dump."""
    return "\n\n-----\n\n".join(all_section_prompts(evidence).values())


def parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = strip_model_text(text)
    candidates = [cleaned]
    match = JSON_RE.search(cleaned)
    if match:
        candidates.append(match.group(0))
    for blob in candidates:
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def parse_report_copy(text: str) -> dict[str, Any] | None:
    data = parse_json_object(text)
    if data and data.get("headline") and data.get("layer1_whats_coming"):
        return data
    return None


def _as_prose(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, dict, tuple)):
        return None
    text = str(value).strip()
    return text or None


def parse_section_copy(text: str, section: str) -> dict[str, Any] | None:
    data = parse_json_object(text)
    if not data:
        return None
    if section == "headline_layer1":
        headline = _as_prose(data.get("headline"))
        layer1 = _as_prose(data.get("layer1_whats_coming"))
        if headline and layer1:
            return {"headline": headline, "layer1_whats_coming": layer1}
        return None
    if section == "layer2":
        nested = data.get("layer2_why_and_business") if isinstance(data.get("layer2_why_and_business"), dict) else {}
        why = _as_prose(data.get("layer2_why") or nested.get("why"))
        business = _as_prose(data.get("layer2_business") or nested.get("business"))
        captions = data.get("chart_captions") or data.get("chart_titles") or {}
        if not isinstance(captions, dict):
            captions = {}
        if why and business:
            return {"why": why, "business": business, "chart_captions": captions}
        return None
    if section == "layer3":
        nested = data.get("layer3_track_record") if isinstance(data.get("layer3_track_record"), dict) else {}
        summary = data.get("layer3_track_record") if not isinstance(data.get("layer3_track_record"), dict) else nested.get("summary")
        examples = data.get("layer3_examples")
        limits = data.get("layer3_limits")
        if examples is None:
            examples = nested.get("examples") if nested else data.get("examples")
        if limits is None:
            limits = nested.get("limits") if nested else data.get("limits")
        if summary is None:
            summary = nested.get("summary") if nested else data.get("summary")
        # Keep raw values so validation can reject lists/dicts instead of stringifying them.
        if summary is None or examples is None:
            return None
        return {"summary": summary, "examples": examples, "limits": limits if limits is not None else ""}
    explainers = data.get("metric_explainers") or data.get("explainers") or {}
    bullets = data.get("analyst_bullets")
    if not isinstance(explainers, dict):
        explainers = {}
    if not isinstance(bullets, list) or not bullets:
        return None
    return {"explainers": explainers, "analyst_bullets": bullets}


def repr_artifact_issues(value: Any, path: str = "copy") -> list[str]:
    issues: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            issues.extend(repr_artifact_issues(item, f"{path}.{key}"))
        return issues
    if isinstance(value, (list, tuple)):
        # Analyst bullets are a list of sentences; nested lists/dicts are artifacts.
        if path.endswith("analyst_bullets"):
            for i, item in enumerate(value):
                if isinstance(item, (list, dict, tuple)):
                    issues.append(f"{path}[{i}] is a raw list/dict instead of prose")
                else:
                    issues.extend(repr_artifact_issues(item, f"{path}[{i}]"))
            return issues
        issues.append(f"{path} is a raw list/dict instead of prose")
        return issues
    text = str(value or "")
    for marker in REPR_MARKERS:
        if marker in text:
            issues.append(f"{path} contains raw Python/JSON repr artifact {marker!r}")
            break
    if DICT_LITERAL_RE.search(text):
        issues.append(f"{path} contains dict-syntax None/True/False")
    stripped = text.strip()
    if stripped.startswith(("[", "{")) and (":" in stripped or "'" in stripped or '"' in stripped):
        issues.append(f"{path} looks like a raw list/dict instead of prose")
    return issues


def _blob(copy: dict) -> str:
    return json.dumps(copy, ensure_ascii=False)


def _mentions_wrong_direction(text: str, name: str, forbidden_phrases: list[str]) -> bool:
    token = name.lower().split("(")[0].strip()
    for sentence in re.split(r"[.!?]", text.lower()):
        if token in sentence and any(p in sentence for p in forbidden_phrases):
            return True
    return False


def _grounding_issues(text: str, evidence: dict, fabricated_numbers) -> list[str]:
    bad = fabricated_numbers(text, evidence)
    bad = [b for b in bad if b not in {"0", "1", "2", "3", "4"}]
    if bad:
        return [f"ungrounded numbers: {bad[:8]}"]
    return []


def validate_section(parsed: dict, evidence: dict, section: str, fabricated_numbers) -> list[str]:
    issues = repr_artifact_issues(parsed, section)
    product = product_kind(evidence)
    banned = TRADE_BANNED if product == "trade_intelligence" else FOOD_BANNED

    if section == "headline_layer1":
        headline = str(parsed.get("headline") or "").strip()
        n_words = word_count(headline)
        if n_words < 6 or n_words > 12:
            issues.append(f"headline word count {n_words} outside 6-12")
        layer1 = str(parsed.get("layer1_whats_coming") or "")
        early = f"{headline} {layer1}".lower()
        for word in banned:
            if re.search(rf"\b{re.escape(word)}\b", early):
                issues.append(f"jargon '{word}' before layer 4")
                break
        issues.extend(_grounding_issues(headline + " " + layer1, evidence, fabricated_numbers))
        if product == "food_intelligence":
            groups = _food_groups(evidence)
            if any(x.lower() == "onion" for x in groups["Mixed"]) and "onion" not in layer1.lower():
                issues.append("onion mixed call not mentioned")
            if any(x.lower() == "potato" for x in groups["Likely pricier next"]):
                if _mentions_wrong_direction(layer1, "potato", ["cheaper", "cool off", "cooling"]):
                    issues.append("potato direction flipped")
        else:
            layer1_l = layer1.lower()
            for port in _trade_groups(evidence)["Likely more congested / delays next"]:
                if port.lower() not in layer1_l and port.split()[0].lower() not in layer1_l:
                    issues.append(f"{port} congestion call missing from layer 1")
                    break
        if layer1 and layer1[-1] not in ".!?":
            issues.append("layer1_whats_coming missing trailing punctuation")
        return issues

    if section == "layer2":
        why = str(parsed.get("why") or "")
        business = str(parsed.get("business") or "")
        early = f"{why} {business}".lower()
        for word in banned:
            if re.search(rf"\b{re.escape(word)}\b", early):
                issues.append(f"jargon '{word}' before layer 4")
                break
        issues.extend(_grounding_issues(why + " " + business, evidence, fabricated_numbers))
        if product == "food_intelligence":
            groups = _food_groups(evidence)
            if any(x.lower() == "onion" for x in groups["Mixed"]):
                if "onion" not in why.lower():
                    issues.append("onion mixed call not mentioned")
                if "disagree" not in why.lower() and "mixed" not in why.lower():
                    issues.append("onion disagreement missing from why text")
        captions = parsed.get("chart_captions") or {}
        if isinstance(captions, dict):
            for title in captions.values():
                if word_count(str(title)) > 12:
                    issues.append("chart title too long")
                    break
        return issues

    if section == "layer3":
        summary = parsed.get("summary")
        examples = parsed.get("examples")
        limits = parsed.get("limits")
        if not isinstance(summary, str) or not isinstance(examples, str):
            issues.append("layer 3 fields must be plain English sentences")
            return issues
        blob = " ".join(str(x or "") for x in (summary, examples, limits))
        issues.extend(_grounding_issues(blob, evidence, fabricated_numbers))
        if product == "food_intelligence":
            if "miss" not in str(examples).lower() and "wrong" not in str(examples).lower():
                issues.append("layer 3 does not mention a miss")
        return issues

    explainers = parsed.get("explainers") or {}
    bullets = parsed.get("analyst_bullets") or []
    prose_bits = [str(v) for v in explainers.values()] + [str(b) for b in bullets]
    issues.extend(_grounding_issues(" ".join(prose_bits), evidence, fabricated_numbers))
    past_dates = historical_backtest_dates(evidence)
    bullet_blob = " ".join(str(b) for b in bullets)
    for date in sorted(past_dates):
        if date and date in bullet_blob:
            issues.append(f"layer 4 cites past backtest date {date}")
            break
    return issues


def apply_section(copy: dict, parsed: dict, section: str) -> dict:
    out = json.loads(json.dumps(copy))
    if section == "headline_layer1":
        out["headline"] = str(parsed["headline"]).strip()
        out["layer1_whats_coming"] = ensure_punct(str(parsed["layer1_whats_coming"]))
        return out
    if section == "layer2":
        out["layer2_why_and_business"]["why"] = ensure_punct(str(parsed["why"]))
        out["layer2_why_and_business"]["business"] = ensure_punct(str(parsed["business"]))
        captions = parsed.get("chart_captions") or {}
        if isinstance(captions, dict):
            for key, value in captions.items():
                mapped = key if key in CHART_KEYS else None
                if mapped and value and word_count(str(value)) <= 12:
                    out["layer4_technical"]["chart_titles"][mapped] = str(value).strip()
        return out
    if section == "layer3":
        out["layer3_track_record"]["summary"] = ensure_punct(str(parsed["summary"]))
        out["layer3_track_record"]["examples"] = ensure_punct(str(parsed["examples"]))
        if parsed.get("limits"):
            out["layer3_track_record"]["limits"] = ensure_punct(str(parsed["limits"]))
        return out
    explainers = parsed.get("explainers") or {}
    if isinstance(explainers, dict):
        for key, value in explainers.items():
            prose = _as_prose(value)
            if prose:
                out["layer4_technical"]["explainers"][key] = ensure_punct(prose)
    bullets = parsed.get("analyst_bullets")
    if isinstance(bullets, list) and bullets:
        cleaned = []
        for item in bullets[:3]:
            prose = _as_prose(item)
            if prose:
                cleaned.append(ensure_punct(prose))
        if cleaned:
            out["layer4_technical"]["analyst_bullets"] = cleaned
    return out


def validate_copy(copy: dict, evidence: dict, fabricated_numbers) -> list[str]:
    issues = []
    headline = str(copy.get("headline") or "").strip()
    n_words = word_count(headline)
    if n_words < 6 or n_words > 12:
        issues.append(f"headline word count {n_words} outside 6-12")
    product = product_kind(evidence)
    banned = TRADE_BANNED if product == "trade_intelligence" else FOOD_BANNED
    early = " ".join([
        headline,
        str(copy.get("layer1_whats_coming") or ""),
        str((copy.get("layer2_why_and_business") or {}).get("why") or ""),
        str((copy.get("layer2_why_and_business") or {}).get("business") or ""),
    ]).lower()
    for word in banned:
        if re.search(rf"\b{re.escape(word)}\b", early):
            issues.append(f"jargon '{word}' before layer 4")
            break
    blob = _blob(copy)
    issues.extend(_grounding_issues(blob, evidence, fabricated_numbers))
    issues.extend(repr_artifact_issues({
        "headline": copy.get("headline"),
        "layer1_whats_coming": copy.get("layer1_whats_coming"),
        "layer2": copy.get("layer2_why_and_business"),
        "layer3": copy.get("layer3_track_record"),
        "explainers": (copy.get("layer4_technical") or {}).get("explainers"),
        "analyst_bullets": (copy.get("layer4_technical") or {}).get("analyst_bullets"),
    }))

    if product == "food_intelligence":
        groups = _food_groups(evidence)
        layer1 = str(copy.get("layer1_whats_coming") or "")
        why = str((copy.get("layer2_why_and_business") or {}).get("why") or "")
        if any(x.lower() == "onion" for x in groups["Mixed"]):
            if "onion" not in (layer1 + " " + why).lower():
                issues.append("onion mixed call not mentioned")
            if "disagree" not in why.lower() and "mixed" not in why.lower():
                issues.append("onion disagreement missing from why text")
        if any(x.lower() == "potato" for x in groups["Likely pricier next"]):
            if _mentions_wrong_direction(layer1, "potato", ["cheaper", "cool off", "cooling"]):
                issues.append("potato direction flipped")
        examples = str((copy.get("layer3_track_record") or {}).get("examples") or "").lower()
        if "miss" not in examples and "wrong" not in examples:
            issues.append("layer 3 does not mention a miss")
    else:
        groups = _trade_groups(evidence)
        layer1 = str(copy.get("layer1_whats_coming") or "").lower()
        for port in groups["Likely more congested / delays next"]:
            if port.lower() not in layer1 and port.split()[0].lower() not in layer1:
                issues.append(f"{port} congestion call missing from layer 1")
                break
    for key in ("layer1_whats_coming",):
        text = str(copy.get(key) or "").strip()
        if text and text[-1] not in ".!?":
            issues.append(f"{key} missing trailing punctuation")
    titles = ((copy.get("layer4_technical") or {}).get("chart_titles") or {})
    for title in titles.values():
        if word_count(str(title)) > 12:
            issues.append("chart title too long")
            break
    return issues


def normalize_copy(copy: dict, fallback: dict) -> dict:
    out = json.loads(json.dumps(fallback))
    if not isinstance(copy, dict):
        return out
    if copy.get("headline"):
        out["headline"] = str(copy["headline"]).strip()
    if copy.get("layer1_whats_coming"):
        out["layer1_whats_coming"] = ensure_punct(str(copy["layer1_whats_coming"]))
    layer2 = copy.get("layer2_why_and_business") or {}
    if isinstance(layer2, dict):
        if layer2.get("why"):
            out["layer2_why_and_business"]["why"] = ensure_punct(str(layer2["why"]))
        if layer2.get("business"):
            out["layer2_why_and_business"]["business"] = ensure_punct(str(layer2["business"]))
    layer3 = copy.get("layer3_track_record") or {}
    if isinstance(layer3, dict):
        for key in ("summary", "examples", "limits"):
            value = layer3.get(key)
            prose = _as_prose(value)
            if prose:
                out["layer3_track_record"][key] = ensure_punct(prose)
    layer4 = copy.get("layer4_technical") or {}
    if isinstance(layer4, dict):
        titles = layer4.get("chart_titles") or layer4.get("chart_captions") or {}
        if isinstance(titles, dict):
            for key, value in titles.items():
                if value and key in out["layer4_technical"]["chart_titles"] and word_count(str(value)) <= 12:
                    out["layer4_technical"]["chart_titles"][key] = str(value).strip()
        explainers = layer4.get("explainers") or layer4.get("metric_explainers") or {}
        if isinstance(explainers, dict):
            for key, value in explainers.items():
                prose = _as_prose(value)
                if prose:
                    out["layer4_technical"]["explainers"][key] = ensure_punct(prose)
        bullets = layer4.get("analyst_bullets")
        if isinstance(bullets, list) and bullets:
            cleaned = [_as_prose(b) for b in bullets[:3]]
            cleaned = [ensure_punct(b) for b in cleaned if b]
            if cleaned:
                out["layer4_technical"]["analyst_bullets"] = cleaned
    out["headline"] = out["headline"].strip()
    return out


def flatten_commentary(copy: dict) -> str:
    layer2 = copy.get("layer2_why_and_business") or {}
    layer3 = copy.get("layer3_track_record") or {}
    parts = [
        copy.get("layer1_whats_coming") or "",
        layer2.get("why") or "",
        layer2.get("business") or "",
        layer3.get("summary") or "",
        layer3.get("examples") or "",
        layer3.get("limits") or "",
    ]
    return " ".join(p.strip() for p in parts if p and str(p).strip())


def section_status_detail(status: dict[str, str]) -> str:
    return "; ".join(f"{name}={status.get(name, 'fallback')}" for name in SECTIONS)
