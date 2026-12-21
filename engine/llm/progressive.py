"""Progressive-depth, three-pillar commentary.

Python computes every call, hit rate, and figure. The LLM only writes narrative
copy grounded on those lists. Failed validation falls back to deterministic copy.
"""
from __future__ import annotations

import json
import re
from typing import Any

from engine.analytics.helpers import json_safe

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]+")

FOOD_BANNED = (
    "yoy", "mom", "cpi", "momentum", "backtest", "baseline", "z-score", "z score",
    "pressure score", "base effect",
)
TRADE_BANNED = ("yoy", "mom", "z-score", "z score", "backtest")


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

    onion_row = next((c for c in ((evidence.get("backtest") or {}).get("today") or {}).get("calls") or [] if c.get("commodity") == "Onion"), None)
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
            f"Onions disagree: wholesale moved {onion_row.get('wholesale_2m_momentum_pct')}% over two months, "
            f"while shop onion prices changed {onion_row.get('retail_mom_prev_pct')}% last month, so the call stays mixed."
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
    calls = ((evidence.get("backtest") or {}).get("today") or {}).get("calls") or []
    bullets = []
    for name in ("Rice", "Tomato", "Onion"):
        row = next((c for c in calls if c.get("commodity") == name), None)
        if not row:
            continue
        bullets.append(
            f"{name}: wholesale {row.get('wholesale_mom_pct')}% this month and {row.get('wholesale_mom_prev_pct')}% last month; "
            f"shop prices changed {row.get('retail_mom_prev_pct')}% last month; call {row.get('call')}."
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
    calls = ((evidence.get("backtest") or {}).get("today") or {}).get("calls") or []
    bullets = []
    for row in calls[:3]:
        bullets.append(f"{row.get('port')}: {row.get('call')}; {row.get('leading_signal')}.")
    while len(bullets) < 3:
        bullets.append("Missing port metrics stay n/a and are never filled.")
    return bullets[:3]


def fallback_copy(evidence: dict) -> dict[str, Any]:
    if str(evidence.get("product") or "") == "trade_intelligence":
        return fallback_trade_copy(evidence)
    return fallback_food_copy(evidence)


def fact_sheet(evidence: dict) -> str:
    return json.dumps(json_safe(evidence), indent=2, ensure_ascii=False)


def system_prompt(product: str) -> str:
    if product == "trade_intelligence":
        return (
            "You write for Data Hunter, an Indian port-and-trade report for ordinary people. "
            "Voice: friendly morning newsletter at the top, clear analyst prose at the bottom. "
            "Hard rules: Use ONLY numbers in the FACTS, copied exactly. Never invent numbers, causes, or events. "
            "The report is FORWARD-LOOKING: what is likely to get more congested or ease next. "
            "Copy every port call direction exactly from CALL LIST. Say likely, never will. "
            "No jargon in the headline or layers 1-2. Output valid JSON only, no markdown fences."
        )
    return (
        "You write for Data Hunter, an Indian food-price report for ordinary people. "
        "Voice: friendly morning newsletter at the top, clear analyst prose at the bottom. "
        "Hard rules: Use ONLY numbers in the FACTS, copied exactly. Never invent numbers, causes, or events. "
        "The report is FORWARD-LOOKING: what is likely to get pricier or cheaper at shops next. "
        "Copy every food call direction exactly from CALL LIST. Never put onion or potato in the wrong group. "
        "Say likely, never will or guaranteed. No jargon (YoY, MoM, CPI, momentum, backtest, baseline) in the headline or layers 1-2. "
        "Mention onion disagreement in the why text when onions are mixed. Mention at least one past miss. "
        "End sentences with punctuation. Output valid JSON only, no markdown fences."
    )


def user_prompt(evidence: dict) -> str:
    product = str(evidence.get("product") or "food_intelligence")
    if product == "trade_intelligence":
        groups = _trade_groups(evidence)
        call_list = "\n".join(f"{k}: {', '.join(v) or 'none'}" for k, v in groups.items())
        keys = """{
 "headline": "forward-looking, under 12 words, names ports likely to get more congested or ease next, no jargon",
 "layer1_whats_coming": "3 short sentences: household/consumer impact first, then business/shipping impact",
 "layer2_why_and_business": {"why": "plain words: vessel queue, berth wait, cargo", "business": "what it means for shippers, industry, and households"},
 "layer3_track_record": {"summary": "how often the rule was right, with the exact date span and sample size", "examples": "one past hit and one past miss", "limits": "honest limits of the short real window"},
 "layer4_technical": {
   "chart_titles": {"calls": "short title", "trends": "short title", "track_record": "short title"},
   "explainers": {"port_pulse": "one plain sentence", "turnaround": "one plain sentence", "anchorage": "one plain sentence", "hit_rate": "one plain sentence"},
   "analyst_bullets": ["bullet with exact numbers", "bullet with exact numbers", "bullet with exact numbers"]
 }
}"""
    else:
        groups = _food_groups(evidence)
        call_list = "\n".join(f"{k}: {', '.join(v) or 'none'}" for k, v in groups.items())
        keys = """{
 "headline": "forward-looking, under 12 words, names foods likely to get pricier or cheaper next, no jargon",
 "layer1_whats_coming": "3 short sentences: everyday household grocery impact first",
 "layer2_why_and_business": {"why": "leading trends in plain words; mention onions disagreement if onions are mixed", "business": "restaurants, traders, packaged-food makers; rainfall records end in Dec 2025"},
 "layer3_track_record": {"summary": "how often the rule was right vs always saying pricier", "examples": "one past correct call and one past miss, with month/year and numbers", "limits": "honest limits"},
 "layer4_technical": {
   "chart_titles": {"calls": "short clean title", "trends": "short clean title", "track_record": "short clean title"},
   "explainers": {"retail_monthly_change": "one plain sentence", "wholesale_momentum": "one plain sentence", "hit_rate": "one plain sentence"},
   "analyst_bullets": ["sharp bullet with exact numbers", "sharp bullet with exact numbers", "sharp bullet with exact numbers"]
 }
}"""
    return (
        "FACTS (Python-computed; copy numbers and call directions exactly):\n"
        + fact_sheet(evidence)
        + "\n\nCALL LIST - copy the direction exactly:\n"
        + call_list
        + "\n\nWrite JSON with exactly these keys:\n"
        + keys
        + "\nReturn only the JSON."
    )


def parse_report_copy(text: str) -> dict[str, Any] | None:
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
        if isinstance(data, dict) and data.get("headline") and data.get("layer1_whats_coming"):
            return data
    return None


def _blob(copy: dict) -> str:
    return json.dumps(copy, ensure_ascii=False)


def _mentions_wrong_direction(text: str, name: str, forbidden_phrases: list[str]) -> bool:
    token = name.lower().split("(")[0].strip()
    for sentence in re.split(r"[.!?]", text.lower()):
        if token in sentence and any(p in sentence for p in forbidden_phrases):
            return True
    return False


def validate_copy(copy: dict, evidence: dict, fabricated_numbers) -> list[str]:
    issues = []
    headline = str(copy.get("headline") or "").strip()
    n_words = word_count(headline)
    if n_words < 6 or n_words > 12:
        issues.append(f"headline word count {n_words} outside 6-12")
    product = str(evidence.get("product") or "food_intelligence")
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
    bad = fabricated_numbers(blob, evidence)
    # Allow small structural integers already used as counts in fallbacks.
    bad = [b for b in bad if b not in {"0", "1", "2", "3", "4"}]
    if bad:
        issues.append(f"ungrounded numbers: {bad[:8]}")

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
            if layer3.get(key):
                out["layer3_track_record"][key] = ensure_punct(str(layer3[key]))
    layer4 = copy.get("layer4_technical") or {}
    if isinstance(layer4, dict):
        titles = layer4.get("chart_titles") or {}
        if isinstance(titles, dict):
            for key, value in titles.items():
                if value and key in out["layer4_technical"]["chart_titles"] and word_count(str(value)) <= 12:
                    out["layer4_technical"]["chart_titles"][key] = str(value).strip()
        explainers = layer4.get("explainers") or {}
        if isinstance(explainers, dict):
            for key, value in explainers.items():
                if value:
                    out["layer4_technical"]["explainers"][key] = ensure_punct(str(value))
        bullets = layer4.get("analyst_bullets")
        if isinstance(bullets, list) and bullets:
            out["layer4_technical"]["analyst_bullets"] = [ensure_punct(str(b)) for b in bullets[:3]]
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
