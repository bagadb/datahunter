import json
from pathlib import Path

import pandas as pd

from engine.llm.adapter import fabricated_numbers, generate_commentary
from engine.llm.progressive import fallback_food_copy, parse_report_copy, validate_copy
from products.food_intelligence.signals import run_backtest
from products.trade_intelligence.history import load_baseline
from products.trade_intelligence.signals import run_backtest as trade_backtest

ROOT = Path(__file__).resolve().parent.parent


def test_food_real_baseline_reproduces_walk_forward_hit_rate():
    nat = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "mandi_history_national.csv")
    cpi = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "cpi_panel_spliced.csv")
    result = run_backtest(
        nat[nat.ym < 202612],
        cpi,
        202612,
        nat_live=nat[nat.ym == 202612],
        decision_date="2026-12-21",
    )
    overall = result["overall"]["next_release"]
    assert overall["calls"] == 1092
    assert overall["correct"] == 974
    assert overall["hit_rate_pct"] == 89.2
    groups = result["today"]["groups"]
    assert "Potato" in groups["Likely pricier next"]
    assert "Tomato" in groups["Likely to cool off next"]
    assert "Onion" in groups["Mixed"]
    onion = next(c for c in result["today"]["calls"] if c["commodity"] == "Onion")
    assert onion["wholesale_2m_momentum_pct"] < 0
    assert onion["retail_mom_prev_pct"] > 0


def test_trade_backtest_uses_real_window_only():
    history = load_baseline()
    result = trade_backtest(history)
    span = result["backtest_span"]
    assert span["first_date"] == "2026-12-14"
    assert span["last_date"] == "2026-12-21"
    assert result["overall"]["calls"] == 6
    assert result["data_notes"]["never_synthesized"] is True
    assert result["overall"]["hit_rate_pct"] == 50.0


def test_progressive_fallback_is_grounded_and_forward_looking():
    nat = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "mandi_history_national.csv")
    cpi = pd.read_csv(ROOT / "baselines" / "food_intelligence" / "cpi_panel_spliced.csv")
    backtest = run_backtest(nat[nat.ym < 202612], cpi, 202612, nat_live=nat[nat.ym == 202612])
    evidence = {"product": "food_intelligence", "backtest": backtest, "forward_calls": backtest["today"]["calls"]}
    copy = fallback_food_copy(evidence)
    assert 6 <= len(copy["headline"].split()) <= 12
    assert copy["layer1_whats_coming"].endswith(".")
    assert "onion" in copy["layer2_why_and_business"]["why"].lower()
    assert "miss" in copy["layer3_track_record"]["examples"].lower()
    issues = validate_copy(copy, evidence, fabricated_numbers)
    assert issues == []


def test_progressive_parser_strips_think_blocks():
    raw = """<think>scratch 12.3</think>
{"headline": "Rice and potato likely pricier next",
 "layer1_whats_coming": "Rice is likely to get pricier next."}
"""
    parsed = parse_report_copy(raw)
    assert parsed is not None
    assert parsed["headline"].startswith("Rice")


def test_generate_commentary_progressive_fallback(monkeypatch):
    for key in (
        "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
        "DATAHUNTER_LLM_API_KEY", "DATAHUNTER_LLM_BASE_URL", "DATAHUNTER_LLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    history = load_baseline()
    backtest = trade_backtest(history)
    evidence = {"product": "trade_intelligence", "backtest": backtest, "forward_calls": backtest["today"]["calls"]}
    result = generate_commentary(evidence)
    assert result.source == "fallback"
    assert result.report_copy
    assert "likely" in result.layman_summary.lower()
    assert result.catchy_headline
