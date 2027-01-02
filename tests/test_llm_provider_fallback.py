from engine.llm.adapter import (
    CommentaryResult,
    fallback_llm_config,
    generate_commentary,
    llm_config,
    llm_configured,
)


def test_lmstudio_defaults(monkeypatch):
    monkeypatch.setenv("DATAHUNTER_LLM_PROVIDER", "lmstudio")
    monkeypatch.delenv("DATAHUNTER_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("DATAHUNTER_LLM_MODEL", raising=False)
    cfg = llm_config()
    assert cfg["base_url"] == "http://localhost:1234/v1"
    assert cfg["model"] == "gemma-4-12b-it-uncensored-heretic"
    assert llm_configured(cfg) is True


def test_groq_fallback_requires_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("DATAHUNTER_LLM_FALLBACK_API_KEY", raising=False)
    assert fallback_llm_config() is None
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    cfg = fallback_llm_config()
    assert cfg["base_url"] == "https://api.groq.com/openai/v1"
    assert cfg["model"] == "openai/gpt-oss-120b"


def test_provider_fallback_when_primary_writes_nothing(monkeypatch):
    monkeypatch.setenv("DATAHUNTER_LLM_PROVIDER", "lmstudio")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    calls = []

    def fake_generate(cfg, evidence, timeout):
        calls.append(cfg["base_url"])
        if "localhost" in cfg["base_url"]:
            return CommentaryResult(text="fallback", source="fallback", grounded=True, detail="LLM call failed: down")
        return CommentaryResult(
            text="Groq wrote this",
            source="llm",
            grounded=True,
            detail="headline_layer1=llm; layer2=llm; layer3=llm; layer4=llm",
            catchy_headline="Groq fallback headline for this brief",
            layman_summary="Kitchen prices are likely to stay sticky. Shoppers will notice.",
        )

    monkeypatch.setattr("engine.llm.adapter._generate_with_cfg", fake_generate)
    result = generate_commentary({"product": "food_intelligence", "backtest": {"today": {"calls": []}}})
    assert calls[0].startswith("http://localhost:1234")
    assert any("groq.com" in c for c in calls)
    assert result.source == "llm"
    assert "provider fallback" in result.detail
