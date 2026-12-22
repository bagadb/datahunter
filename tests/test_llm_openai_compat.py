import requests

from engine.llm.adapter import (
    _call_llm,
    _call_section,
    _chat_payload,
    _progressive_payload,
    fabricated_numbers,
)


GROQ_CFG = {
    "base_url": "https://api.groq.com/openai/v1",
    "api_key": "gsk-test",
    "model": "openai/gpt-oss-120b",
    "kaggle": "1",
}

NGROK_CFG = {
    "base_url": "https://rasping-retry-caboose.ngrok-free.dev/v1",
    "api_key": "kaggle-key",
    "model": "kaggle-llm",
    "kaggle": "1",
}

NEGATIVE_EVIDENCE = {
    "product": "food_intelligence",
    "rainfall_anomaly": -6.31,
    "price_change_pct": -5.1,
    "note": "Mandi prices moved -6.31 versus last print.",
}


class FakeResp:
    def __init__(self, status, payload=None, headers=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}
        self.text = text or ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


def _stub_progressive_prompts(monkeypatch):
    monkeypatch.setattr("engine.llm.adapter.progressive.section_user_prompt", lambda e, s: "prompt")
    monkeypatch.setattr("engine.llm.adapter.progressive.section_prompt_text", lambda e, s: "prompt")
    monkeypatch.setattr("engine.llm.adapter.progressive.system_prompt", lambda p, s: "system")


def test_groq_gpt_oss_omits_chat_template_kwargs_and_sets_reasoning_effort(monkeypatch):
    _stub_progressive_prompts(monkeypatch)
    chat = _chat_payload(GROQ_CFG, "hello", json_mode=True)
    assert "chat_template_kwargs" not in chat
    assert chat["reasoning_effort"] == "low"

    layer2 = _progressive_payload(GROQ_CFG, {"product": "food_intelligence"}, True, "layer2")
    assert "chat_template_kwargs" not in layer2
    assert layer2["reasoning_effort"] == "low"
    assert layer2["max_tokens"] == 900

    layer4 = _progressive_payload(GROQ_CFG, {"product": "food_intelligence"}, True, "layer4")
    assert "chat_template_kwargs" not in layer4
    assert layer4["reasoning_effort"] == "low"
    assert layer4["max_tokens"] >= 1200


def test_standard_openai_hosts_never_receive_chat_template_kwargs():
    for base, model in (
        ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
        ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.0-flash"),
        ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
        ("https://api.openai.com/v1", "gpt-4o-mini"),
    ):
        cfg = {"base_url": base, "api_key": "k", "model": model, "kaggle": "1"}
        body = _chat_payload(cfg, "hello", json_mode=False)
        assert "chat_template_kwargs" not in body
        assert "reasoning_effort" not in body


def test_ngrok_and_kaggle_llm_keep_chat_template_kwargs(monkeypatch):
    _stub_progressive_prompts(monkeypatch)
    chat = _chat_payload(NGROK_CFG, "hello", json_mode=True)
    assert chat["chat_template_kwargs"] == {"enable_thinking": False}
    assert "reasoning_effort" not in chat

    progressive = _progressive_payload(NGROK_CFG, {"product": "food_intelligence"}, True, "layer4")
    assert progressive["chat_template_kwargs"] == {"enable_thinking": False}
    assert progressive["max_tokens"] == 900

    local_cfg = {
        "base_url": "http://127.0.0.1:8000/v1",
        "api_key": "local",
        "model": "Qwen/Qwen3-8B-AWQ",
        "kaggle": "",
    }
    local = _chat_payload(local_cfg, "hello", json_mode=False)
    assert local["chat_template_kwargs"] == {"enable_thinking": False}


def test_negative_evidence_grounds_unsigned_magnitudes():
    assert fabricated_numbers("Rainfall fell by 6.31% after a 5.1% drop.", NEGATIVE_EVIDENCE) == []
    assert fabricated_numbers("The anomaly remains -6.31.", NEGATIVE_EVIDENCE) == []
    bad = fabricated_numbers("Rainfall fell by 6.32% and onion hit 99.9.", NEGATIVE_EVIDENCE)
    assert "6.32" in bad
    assert "99.9" in bad
    # Positive evidence still does not ground a fabricated figure.
    assert "6.31" in fabricated_numbers("fell by 6.31%", {"rainfall_anomaly": 1.2})


def test_http_429_honors_numeric_retry_after(monkeypatch):
    sleeps = []
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "json": json})
        if len(calls) == 1:
            return FakeResp(429, headers={"Retry-After": "45"}, text="slow down")
        return FakeResp(200, payload={"choices": [{"message": {"content": '{"ok": true}'}}]})

    monkeypatch.setattr("engine.llm.adapter.requests.post", fake_post)
    monkeypatch.setattr("engine.llm.adapter.time.sleep", lambda s: sleeps.append(s))

    raw = _call_llm(GROQ_CFG, "hello", timeout=20)
    assert raw == '{"ok": true}'
    assert sleeps == [30.0]
    assert len(calls) == 2
    assert "chat_template_kwargs" not in calls[0]["json"]
    assert calls[0]["json"]["reasoning_effort"] == "low"


def test_section_call_retries_after_retry_after(monkeypatch):
    _stub_progressive_prompts(monkeypatch)
    sleeps = []
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        if len(calls) == 1:
            return FakeResp(429, headers={"Retry-After": "2.5"}, text="slow down")
        return FakeResp(200, payload={"choices": [{"message": {"content": "section-ok"}}]})

    monkeypatch.setattr("engine.llm.adapter.requests.post", fake_post)
    monkeypatch.setattr("engine.llm.adapter.time.sleep", lambda s: sleeps.append(s))

    raw = _call_section(GROQ_CFG, {"product": "food_intelligence"}, "layer4", timeout=60)
    assert raw == "section-ok"
    assert sleeps == [2.5]
    assert calls[0]["max_tokens"] >= 1200
    assert "chat_template_kwargs" not in calls[0]
