from engine.llm.adapter import (
    fabricated_numbers,
    fallback_narrative,
    generate_commentary,
    llm_config,
    parse_narrative_payload,
    sentence_count,
    word_count,
)


EVIDENCE = {
    "product": "food_intelligence",
    "signal_counts": {"WARNING": 0, "WATCH": 7, "EASING": 12, "total": 21},
    "top_signals": [{"commodity": "Rice", "signal": "WATCH", "pressure_score": 9.16}],
    "cpi_latest_month": "2026-11",
    "cpi_headline": [{"code": "01.1", "inflation": 9.04}],
    "mandi_latest_month": "2026-12",
    "mandi_latest_is_month_to_date": True,
    "run_date": "2026-12-21",
}

TRADE_EVIDENCE = {
    "product": "trade_intelligence",
    "pulse_index": 42.3,
    "counts": {"CONGESTED": 1, "ELEVATED": 1, "NORMAL": 2, "n/a": 1, "ports": 5, "scored": 4},
    "ports": [
        {"port": "Paradip", "status": "CONGESTED", "cargo_t": 365749.0, "anchorage": 13.0},
        {"port": "JNPA", "status": "NORMAL", "cargo_t": 305455.86, "anchorage": None},
    ],
    "run_date": "2026-12-21",
}


def _clear_llm_env(monkeypatch):
    for key in (
        "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
        "DATAHUNTER_LLM_API_KEY", "DATAHUNTER_LLM_BASE_URL", "DATAHUNTER_LLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)


def test_fallback_when_key_unset(monkeypatch):
    _clear_llm_env(monkeypatch)
    result = generate_commentary(EVIDENCE)
    assert result.source == "fallback"
    assert result.grounded
    assert "9.16" in result.text or "WATCH" in result.text
    assert 6 <= word_count(result.catchy_headline) <= 12
    assert 2 <= sentence_count(result.layman_summary) <= 4
    assert "likely" in result.layman_summary
    assert "additionally" in result.layman_summary


def test_trade_fallback_headline_and_layman(monkeypatch):
    _clear_llm_env(monkeypatch)
    result = generate_commentary(TRADE_EVIDENCE)
    assert result.source == "fallback"
    assert "Paradip" in result.catchy_headline
    assert "42.3" in result.catchy_headline or "42.3" in result.layman_summary
    assert 6 <= word_count(result.catchy_headline) <= 12
    assert 2 <= sentence_count(result.layman_summary) <= 4
    assert fabricated_numbers(result.catchy_headline + " " + result.layman_summary, TRADE_EVIDENCE) == []


def test_food_fallback_is_grounded():
    result = fallback_narrative(EVIDENCE)
    blob = " ".join([result.catchy_headline, result.layman_summary, result.text])
    assert fabricated_numbers(blob, EVIDENCE) == []
    assert "Rice" in result.catchy_headline
    assert "9.04" in result.layman_summary


def test_fabricated_numbers_detected():
    bad = fabricated_numbers("Onion inflation will hit 99.9 percent next month.", EVIDENCE)
    assert "99.9" in bad


def test_grounded_numbers_accepted():
    bad = fabricated_numbers("WATCH count is 7 and Rice score is 9.16.", EVIDENCE)
    assert bad == []


def test_kaggle_env_overrides_legacy(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("DATAHUNTER_LLM_BASE_URL", "https://rasping-retry-caboose.ngrok-free.dev/v1")
    monkeypatch.setenv("DATAHUNTER_LLM_API_KEY", "kaggle-key")
    cfg = llm_config()
    assert cfg["base_url"] == "https://rasping-retry-caboose.ngrok-free.dev/v1"
    assert cfg["api_key"] == "kaggle-key"
    assert cfg["model"] == "kaggle-llm"
    assert cfg["kaggle"] == "1"


def test_parse_qwen_json_with_think_tags():
    raw = """<think>scratch work 123</think>
```json
{"catchy_headline": "Rice leads seven foods on a caution watch",
 "layman_summary": "Kitchen prices are likely to stay sticky due to foods on a caution list, and additionally this is going to impact shoppers. Official food inflation last came in at 9.04 percent.",
 "commentary": "WATCH count is 7 and Rice score is 9.16."}
```"""
    parsed = parse_narrative_payload(raw)
    assert parsed is not None
    assert parsed["catchy_headline"].startswith("Rice leads")
