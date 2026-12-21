from engine.llm.adapter import fabricated_numbers, generate_commentary


EVIDENCE = {
    "signal_counts": {"WARNING": 0, "WATCH": 7, "EASING": 12, "total": 21},
    "top_signals": [{"commodity": "Rice", "signal": "WATCH", "pressure_score": 9.16}],
    "cpi_latest_month": "2026-11",
    "run_date": "2026-12-21",
}


def test_fallback_when_key_unset(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    result = generate_commentary(EVIDENCE)
    assert result.source == "fallback"
    assert result.grounded
    assert "9.16" in result.text or "WATCH" in result.text


def test_fabricated_numbers_detected():
    bad = fabricated_numbers("Onion inflation will hit 99.9 percent next month.", EVIDENCE)
    assert "99.9" in bad


def test_grounded_numbers_accepted():
    bad = fabricated_numbers("WATCH count is 7 and Rice score is 9.16.", EVIDENCE)
    assert bad == []
