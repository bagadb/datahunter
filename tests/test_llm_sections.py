import json
from pathlib import Path

import pandas as pd

from engine.llm.adapter import fabricated_numbers, generate_commentary
from engine.llm.progressive import (
    MAX_PROMPT_CHARS,
    SECTIONS,
    all_section_prompts,
    fallback_copy,
    format_example_sentences,
    historical_backtest_dates,
    parse_section_copy,
    repr_artifact_issues,
    section_prompt_text,
    validate_copy,
    validate_section,
)
from products.food_intelligence.signals import run_backtest
from products.trade_intelligence.history import load_baseline
from products.trade_intelligence.signals import run_backtest as trade_backtest

ROOT = Path(__file__).resolve().parent.parent


def _food_evidence() -> dict:
    nat = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "mandi_history_national.csv")
    cpi = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "cpi_panel_spliced.csv")
    backtest = run_backtest(
        nat[nat.ym < 202612],
        cpi,
        202612,
        nat_live=nat[nat.ym == 202612],
        decision_date="2026-12-21",
    )
    return {
        "product": "food_intelligence",
        "run_date": "2026-12-21",
        "headline": "Mandi 2026-12 vs CPI 2026-11: 0 WARNING, 7 WATCH, 12 EASING.",
        "mandi_latest_month": "2026-12",
        "cpi_latest_month": "2026-11",
        "mandi_latest_is_month_to_date": True,
        "cpi_headline": [{"code": "01.1", "inflation": 9.04}],
        "backtest": backtest,
        "forward_calls": backtest["today"]["calls"],
        "rainfall_note": "Rainfall records end in December 2025, so this year's weather cannot be judged.",
        "freshness": {
            "agmarknet": {"last_updated": "2026-12", "ok": True, "stale": True, "fallback": "fixture"},
            "mospi_cpi": {"last_updated": "2026-11", "ok": True, "stale": False},
        },
    }


def _trade_evidence() -> dict:
    history = load_baseline()
    backtest = trade_backtest(history)
    return {
        "product": "trade_intelligence",
        "run_date": "2026-12-21",
        "headline": "Port Pulse 42.3: 1 CONGESTED, 1 ELEVATED, 2 NORMAL, 1 n/a.",
        "pulse_index": 42.3,
        "ports": [
            {"port": "Paradip", "status": "CONGESTED", "cargo_t": 365749.0, "anchorage": 13.0},
            {"port": "New Mangalore", "status": "ELEVATED", "cargo_t": 106603.0, "anchorage": 6.0},
            {"port": "JNPA", "status": "NORMAL", "cargo_t": 305455.86, "anchorage": None},
        ],
        "backtest": backtest,
        "forward_calls": backtest["today"]["calls"],
        "freshness": {
            "mangalore": {"last_updated": "2026-12-21", "ok": True, "stale": True, "fallback": "fixture"},
            "paradip": {"last_updated": "2026-12-20", "ok": True, "stale": False},
        },
    }


def test_food_and_trade_section_prompts_stay_under_char_cap():
    for evidence in (_food_evidence(), _trade_evidence()):
        prompts = all_section_prompts(evidence)
        assert set(prompts) == set(SECTIONS)
        for section, prompt in prompts.items():
            assert len(prompt) < MAX_PROMPT_CHARS, f"{evidence['product']} {section} is {len(prompt)} chars"
            assert len(prompt) < 8000
            # Hosted Qwen window is 8192 tokens; 8000 chars is a conservative stand-in.
            assert "FACTS (Python-computed" in prompt


def test_layer3_examples_are_plain_english_not_python_repr():
    for evidence in (_food_evidence(), _trade_evidence()):
        sentences = format_example_sentences(evidence)
        assert 1 <= len(sentences) <= 4
        blob = " ".join(sentences)
        assert "[{" not in blob
        assert "{'" not in blob
        prompt = section_prompt_text(evidence, "layer3")
        assert "[{" not in prompt
        assert "{'" not in prompt
        assert "': '" not in prompt


def test_layer4_prompt_excludes_past_backtest_example_dates():
    trade = _trade_evidence()
    prompt = section_prompt_text(trade, "layer4")
    past = historical_backtest_dates(trade)
    assert past, "trade backtest should expose past example dates"
    for date in past:
        assert date not in prompt, date
    # Today's Paradip figure from the live board must still be present.
    assert "13" in prompt
    food = _food_evidence()
    food_prompt = section_prompt_text(food, "layer4")
    for date in historical_backtest_dates(food):
        assert date not in food_prompt, date
    assert "Onion" in food_prompt


def test_repr_validator_rejects_python_dict_list_strings():
    live_bug = (
        "[{'port': 'Paradip', 'date': '2026-12-16', 'call': 'Likely more congested / delays next', "
        "'outcome': 'Likely more congested / delays next', 'verdict': 'Right'}]"
    )
    issues = repr_artifact_issues(live_bug, "layer3.examples")
    assert issues
    parsed = parse_section_copy(
        json.dumps({
            "layer3_track_record": "The rule was right 3 of 6 times.",
            "layer3_examples": live_bug,
            "layer3_limits": "Short window.",
        }),
        "layer3",
    )
    trade = _trade_evidence()
    section_issues = validate_section(parsed, trade, "layer3", fabricated_numbers)
    assert any("repr" in i or "list/dict" in i for i in section_issues)

    copy = fallback_copy(trade)
    copy["layer3_track_record"]["examples"] = live_bug
    full_issues = validate_copy(copy, trade, fabricated_numbers)
    assert any("repr" in i or "list/dict" in i for i in full_issues)


def test_layer3_parser_does_not_stringify_raw_lists():
    raw = json.dumps({
        "layer3_track_record": "The rule was right 3 of 6 times.",
        "layer3_examples": [{"port": "Paradip", "date": "2026-12-16"}],
        "layer3_limits": "Short window.",
    })
    parsed = parse_section_copy(raw, "layer3")
    assert parsed is not None
    assert isinstance(parsed["examples"], list)
    issues = validate_section(parsed, _trade_evidence(), "layer3", fabricated_numbers)
    assert issues


def _ok_payloads(evidence: dict) -> dict[str, str]:
    copy = fallback_copy(evidence)
    layer2 = copy["layer2_why_and_business"]
    layer3 = copy["layer3_track_record"]
    layer4 = copy["layer4_technical"]
    return {
        "headline_layer1": json.dumps({
            "headline": copy["headline"],
            "layer1_whats_coming": copy["layer1_whats_coming"],
        }),
        "layer2": json.dumps({
            "layer2_why": layer2["why"],
            "layer2_business": layer2["business"],
            "chart_captions": layer4["chart_titles"],
        }),
        "layer3": json.dumps({
            "layer3_track_record": layer3["summary"],
            "layer3_examples": layer3["examples"],
            "layer3_limits": layer3["limits"],
        }),
        "layer4": json.dumps({
            "metric_explainers": {
                "port_pulse": "Port Pulse is a score that rises when cargo is moving and falls when queues look tight.",
                "anchorage": "Anchorage is the count of ships waiting outside the berths.",
                "hit_rate": "The hit rate is the share of past queue calls that matched the next day's queue move.",
            },
            "analyst_bullets": layer4["analyst_bullets"],
        }),
    }


def test_partial_section_fallback_keeps_valid_llm_sections(monkeypatch):
    evidence = _trade_evidence()
    payloads = _ok_payloads(evidence)
    llm_layer1 = "Paradip is likely to see more congestion or delays next. New Mangalore is likely to ease. Other ports stay on watch."
    payloads["headline_layer1"] = json.dumps({
        "headline": "Paradip likely more congested; New Mangalore easing",
        "layer1_whats_coming": llm_layer1,
    })

    def fake_call(cfg, ev, section, timeout):
        if section == "layer3":
            raise RuntimeError("layer3 endpoint failed")
        return payloads[section]

    monkeypatch.setenv("DATAHUNTER_LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("DATAHUNTER_LLM_API_KEY", "kaggle-key")
    monkeypatch.setenv("DATAHUNTER_LLM_MODEL", "kaggle-llm")
    monkeypatch.setattr("engine.llm.adapter._call_section", fake_call)

    result = generate_commentary(evidence)
    assert result.source == "llm"
    assert result.layman_summary == llm_layer1
    fallback = fallback_copy(evidence)
    assert result.report_copy["layer3_track_record"]["examples"] == fallback["layer3_track_record"]["examples"]
    assert "[{" not in result.report_copy["layer3_track_record"]["examples"]
    assert "headline_layer1=llm" in result.detail
    assert "layer2=llm" in result.detail
    assert "layer3=fallback:" in result.detail
    assert "layer4=llm" in result.detail
    assert "layer3 endpoint failed" in result.detail


def test_qwen_think_tags_stripped_from_section_json():
    raw = """<think>scratch 12.3</think>
{"headline": "Paradip likely more congested next for cargo",
 "layer1_whats_coming": "Paradip is likely to see more delays next."}
"""
    parsed = parse_section_copy(raw, "headline_layer1")
    assert parsed is not None
    assert parsed["headline"].startswith("Paradip")
