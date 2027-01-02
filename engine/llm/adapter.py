"""Optional OpenAI-compatible commentary adapter.

Python computes every metric. The LLM may only write grounded interpretation
that references those values. When no LLM endpoint is configured, a
deterministic fallback is used. Fabricated numbers fail closed to the fallback.

Default local provider (LM Studio on the same PC):
  DATAHUNTER_LLM_BASE_URL  default http://localhost:1234/v1 when DATAHUNTER_LLM_PROVIDER=lmstudio
  DATAHUNTER_LLM_MODEL     default gemma-4-12b-it-uncensored-heretic
  DATAHUNTER_LLM_API_KEY   optional for LM Studio

Fallback provider (Groq):
  DATAHUNTER_LLM_FALLBACK_BASE_URL  default https://api.groq.com/openai/v1
  DATAHUNTER_LLM_FALLBACK_MODEL     default openai/gpt-oss-120b
  GROQ_API_KEY or DATAHUNTER_LLM_FALLBACK_API_KEY

Hosted Kaggle / vLLM wiring still works:
  DATAHUNTER_LLM_BASE_URL, DATAHUNTER_LLM_API_KEY, DATAHUNTER_LLM_MODEL

Legacy aliases LLM_API_KEY, LLM_BASE_URL and LLM_MODEL still work.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse

import requests

from engine.analytics.helpers import json_safe
from engine.llm import progressive

NUMBER_RE = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?")
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]+")

DEFAULT_KAGGLE_MODEL = "kaggle-llm"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
DEFAULT_LMSTUDIO_BASE = "http://localhost:1234/v1"
DEFAULT_LMSTUDIO_MODEL = "gemma-4-12b-it-uncensored-heretic"
DEFAULT_GROQ_BASE = "https://api.groq.com/openai/v1"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
VLLM_HOST_MARKERS = ("ngrok", "kaggle")
LOCAL_HOSTS = ("localhost", "127.0.0.1")
GPT_OSS_LAYER4_MAX_TOKENS = 1200
MAX_LLM_RETRY_AFTER_S = 30.0
LLM_CALLS: list[dict[str, Any]] = []
LLM_ELAPSED_S = 0.0


def reset_llm_calls() -> None:
    global LLM_ELAPSED_S
    LLM_CALLS.clear()
    LLM_ELAPSED_S = 0.0


def llm_call_log() -> list[dict[str, Any]]:
    return list(LLM_CALLS)


def llm_elapsed_s() -> float:
    return round(LLM_ELAPSED_S, 3)


@dataclass
class CommentaryResult:
    text: str
    source: str  # llm | fallback
    grounded: bool
    detail: str = ""
    catchy_headline: str = ""
    layman_summary: str = ""
    report_copy: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _remember_number(value: Any, out: set[str]) -> None:
    out.add(_norm_num(value))
    try:
        x = float(value)
    except (TypeError, ValueError):
        return
    # Plain-English copy often drops the minus: "-6.31" in evidence still
    # grounds "fell by 6.31%" / "6.31% drop".
    if x < 0:
        out.add(_norm_num(abs(x)))


def _collect_numbers(obj: Any, out: set[str]) -> None:
    if obj is None:
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_numbers(v, out)
        return
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_numbers(v, out)
        return
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        if isinstance(obj, float) and (obj != obj):  # NaN
            return
        _remember_number(obj, out)
        # also accept common rounded forms
        if isinstance(obj, float):
            for d in (0, 1, 2, 3):
                _remember_number(round(obj, d), out)
        return
    if isinstance(obj, str):
        for m in NUMBER_RE.findall(obj):
            _remember_number(m, out)


def _norm_num(value: Any) -> str:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.6f}".rstrip("0").rstrip(".")


def allowed_numbers(evidence: dict) -> set[str]:
    found: set[str] = set()
    _collect_numbers(json_safe(evidence), found)
    # years / months that appear in dates are allowed via evidence strings
    return found


def fabricated_numbers(text: str, evidence: dict) -> list[str]:
    allowed = allowed_numbers(evidence)
    bad = []
    for raw in NUMBER_RE.findall(text or ""):
        n = _norm_num(raw)
        if n not in allowed:
            # allow small integers that are structural (section counts already in evidence)
            bad.append(raw)
    return bad


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def sentence_count(text: str) -> int:
    bits = SENTENCE_RE.findall((text or "").strip())
    if bits:
        return len(bits)
    return 1 if (text or "").strip() else 0


def _provider_name() -> str:
    return (os.environ.get("DATAHUNTER_LLM_PROVIDER") or "").strip().lower()


def llm_config() -> dict[str, str]:
    """Resolve LM Studio, hosted Kaggle, then legacy LLM_* aliases."""
    provider = _provider_name()
    kaggle_base = os.environ.get("DATAHUNTER_LLM_BASE_URL", "").strip()
    legacy_base = os.environ.get("LLM_BASE_URL", "").strip()
    if provider in {"lmstudio", "lm-studio", "local"}:
        base = (kaggle_base or DEFAULT_LMSTUDIO_BASE).rstrip("/")
        model = os.environ.get("DATAHUNTER_LLM_MODEL", "").strip() or DEFAULT_LMSTUDIO_MODEL
        api_key = (
            os.environ.get("DATAHUNTER_LLM_API_KEY", "").strip()
            or os.environ.get("LLM_API_KEY", "").strip()
            or "lm-studio"
        )
        return {
            "base_url": base,
            "api_key": api_key,
            "model": model,
            "kaggle": "",
            "provider": "lmstudio",
        }
    base = (kaggle_base or legacy_base or DEFAULT_OPENAI_BASE).rstrip("/")
    api_key = (
        os.environ.get("DATAHUNTER_LLM_API_KEY", "").strip()
        or os.environ.get("LLM_API_KEY", "").strip()
    )
    model = os.environ.get("DATAHUNTER_LLM_MODEL", "").strip()
    if not model:
        if kaggle_base:
            model = DEFAULT_KAGGLE_MODEL
        else:
            model = os.environ.get("LLM_MODEL", "").strip() or DEFAULT_OPENAI_MODEL
    return {
        "base_url": base,
        "api_key": api_key,
        "model": model,
        "kaggle": "1" if kaggle_base else "",
        "provider": provider or ("kaggle" if kaggle_base else "openai"),
    }


def fallback_llm_config() -> dict[str, str] | None:
    """Groq (or another OpenAI-compatible fallback). None if no key is configured."""
    api_key = (
        os.environ.get("DATAHUNTER_LLM_FALLBACK_API_KEY", "").strip()
        or os.environ.get("GROQ_API_KEY", "").strip()
    )
    if not api_key:
        return None
    base = (
        os.environ.get("DATAHUNTER_LLM_FALLBACK_BASE_URL", "").strip()
        or DEFAULT_GROQ_BASE
    ).rstrip("/")
    model = os.environ.get("DATAHUNTER_LLM_FALLBACK_MODEL", "").strip() or DEFAULT_GROQ_MODEL
    return {
        "base_url": base,
        "api_key": api_key,
        "model": model,
        "kaggle": "",
        "provider": "groq",
    }


def llm_configured(cfg: dict[str, str] | None = None) -> bool:
    cfg = cfg or llm_config()
    if cfg.get("kaggle"):
        return True
    host = _base_url_host(cfg)
    if host in LOCAL_HOSTS or cfg.get("provider") == "lmstudio":
        return True
    return bool(cfg.get("api_key"))


def commentary_source_label(
    source: str | None,
    detail: str | None = None,
    model: str | None = None,
) -> str:
    """Human-readable commentary source for logs and run summaries."""
    text = (source or "").strip()
    if text.startswith("llm"):
        if "(" in text:
            label = text
        else:
            resolved = (model or llm_config().get("model") or DEFAULT_KAGGLE_MODEL).strip()
            label = f"llm ({resolved})"
        if "partial fallback:" in label:
            return label
        detail_txt = (detail or "").strip()
        if "fallback:" in detail_txt and any(f"{name}=llm" in detail_txt for name in ("headline_layer1", "layer2", "layer3", "layer4")):
            failed = [
                part.split("=", 1)[0]
                for part in detail_txt.split(";")
                if "=fallback:" in part.replace(" ", "")
            ]
            if failed:
                return f"{label}; partial fallback: {', '.join(s.strip() for s in failed)}"
        return label
    if text.startswith("fallback:"):
        return text
    reason = (detail or text or "deterministic fallback").strip()
    if reason.lower().startswith("fallback"):
        reason = reason.split(":", 1)[-1].strip() or "deterministic fallback"
    return f"fallback: {reason}"


def _product_kind(evidence: dict) -> str:
    product = str(evidence.get("product") or "")
    if product == "trade_intelligence" or "pulse_index" in evidence or evidence.get("ports"):
        return "trade_intelligence"
    return "food_intelligence"


def _food_bits(evidence: dict) -> dict[str, Any]:
    counts = evidence.get("signal_counts") or {}
    top = evidence.get("top_signals") or []
    leader = (top[0] or {}).get("commodity") if top else None
    food = None
    for row in evidence.get("cpi_headline") or []:
        if row.get("code") == "01.1":
            food = row.get("inflation")
            break
    return {
        "warning": counts.get("WARNING", 0),
        "watch": counts.get("WATCH", 0),
        "easing": counts.get("EASING", 0),
        "leader": leader or "Staple foods",
        "food_inflation": food,
        "partial": bool(evidence.get("mandi_latest_is_month_to_date")),
        "mandi_month": evidence.get("mandi_latest_month") or "this month",
    }


def _trade_bits(evidence: dict) -> dict[str, Any]:
    counts = evidence.get("counts") or {}
    ports = evidence.get("ports") or []
    congested = [p for p in ports if p.get("status") == "CONGESTED"]
    elevated = [p for p in ports if p.get("status") == "ELEVATED"]
    lead = congested[0] if congested else (elevated[0] if elevated else (ports[0] if ports else {}))
    return {
        "pulse": evidence.get("pulse_index"),
        "congested": counts.get("CONGESTED", 0),
        "elevated": counts.get("ELEVATED", 0),
        "normal": counts.get("NORMAL", 0),
        "missing": counts.get("n/a", 0),
        "lead_port": lead.get("port") or "A major port",
        "lead_status": lead.get("status") or "n/a",
        "lead_anchorage": lead.get("anchorage"),
        "lead_cargo": lead.get("cargo_t"),
    }


def fallback_headline(evidence: dict) -> str:
    if _product_kind(evidence) == "trade_intelligence":
        bits = _trade_bits(evidence)
        pulse = bits["pulse"]
        pulse_txt = "n/a" if pulse is None else str(pulse)
        if bits["congested"]:
            headline = f"{bits['lead_port']} is jammed and the pulse sits at {pulse_txt}"
        elif bits["elevated"]:
            headline = f"{bits['lead_port']} looks stretched and the pulse sits at {pulse_txt}"
        else:
            headline = f"Most ports look calm and the pulse sits at {pulse_txt}"
    else:
        bits = _food_bits(evidence)
        if bits["warning"]:
            headline = f"{bits['leader']} leads {bits['warning']} foods flashing a warning"
        elif bits["watch"]:
            headline = f"{bits['leader']} leads {bits['watch']} foods on a caution watch"
        else:
            headline = f"{bits['leader']} stays quiet as most food prices ease"
    words = headline.split()
    if len(words) > 12:
        headline = " ".join(words[:12])
    if len(headline.split()) < 6:
        headline = headline + " in this brief"
    return headline


def fallback_layman(evidence: dict) -> str:
    if _product_kind(evidence) == "trade_intelligence":
        bits = _trade_bits(evidence)
        pulse = bits["pulse"]
        pulse_txt = "n/a" if pulse is None else str(pulse)
        wait = bits["lead_anchorage"]
        if bits["lead_status"] == "CONGESTED" and wait not in (None, "", "n/a"):
            reason = f"{bits['lead_port']} looking jammed with {int(float(wait))} ships waiting"
        elif bits["congested"] or bits["elevated"]:
            reason = f"{bits['lead_port']} looking busy on the latest daily print"
        else:
            reason = "most scored ports still moving cargo without a long queue"
        sentences = [
            (
                f"Port delays are likely to linger due to {reason}, and additionally this is going "
                "to impact how quickly goods move through Indian harbours."
            ),
            f"The overall port score sits at {pulse_txt}.",
        ]
        if bits["missing"]:
            sentences.append("One harbour could not be scored, so that gap stays blank rather than guessed.")
        else:
            sentences.append("Every scored harbour is shown as printed; missing numbers stay blank.")
        return " ".join(sentences)

    bits = _food_bits(evidence)
    if bits["warning"]:
        reason = f"{bits['warning']} foods flashing a warning, led by {bits['leader']}"
        outlook = "Kitchen prices are likely to jump"
    elif bits["watch"]:
        reason = f"{bits['watch']} foods on a caution list, led by {bits['leader']}"
        outlook = "Kitchen prices are likely to stay sticky"
    else:
        reason = f"most tracked foods cooling, with {bits['leader']} still the one to watch"
        outlook = "Kitchen prices are likely to ease"
    sentences = [
        (
            f"{outlook} due to {reason}, and additionally this is going to impact "
            "what shoppers pay after the next official food inflation print."
        )
    ]
    if bits["food_inflation"] is not None:
        sentences.append(f"Official food inflation last came in at {bits['food_inflation']} percent.")
    if bits["partial"]:
            sentences.append("Wholesale prices this month are still a partial snapshot, so the picture can still move.")
    else:
        sentences.append("The latest wholesale month is closed, so this reading is the full-month picture.")
    return " ".join(sentences)


def fallback_commentary(evidence: dict) -> str:
    counts = evidence.get("signal_counts") or evidence.get("counts") or {}
    headline = evidence.get("headline") or "Deterministic summary of this run."
    bits = [headline]
    if counts:
        bits.append(
            "Signals: "
            + ", ".join(f"{k} {v}" for k, v in counts.items() if k != "total")
            + f" (total {counts.get('total', counts.get('ports', 'n/a'))})."
        )
    top = evidence.get("top_signals") or []
    if top:
        bits.append("Highest pressure: " + "; ".join(
            f"{r.get('commodity')} ({r.get('signal')}, score {r.get('pressure_score')})" for r in top[:3]
        ) + ".")
    bits.append("All figures above were computed in Python from source snapshots. Missing values are n/a.")
    return " ".join(bits)


def fallback_narrative(evidence: dict) -> CommentaryResult:
    copy = progressive.fallback_copy(evidence) if evidence.get("backtest") or evidence.get("forward_calls") else None
    if copy:
        return CommentaryResult(
            text=progressive.flatten_commentary(copy),
            source="fallback",
            grounded=True,
            detail="deterministic fallback",
            catchy_headline=copy["headline"],
            layman_summary=copy["layer1_whats_coming"],
            report_copy=copy,
        )
    return CommentaryResult(
        text=fallback_commentary(evidence),
        source="fallback",
        grounded=True,
        detail="deterministic fallback",
        catchy_headline=fallback_headline(evidence),
        layman_summary=fallback_layman(evidence),
    )


def _strip_model_text(text: str) -> str:
    cleaned = THINK_RE.sub("", text or "")
    cleaned = cleaned.replace("```json", "").replace("```", "")
    return cleaned.strip()


def parse_narrative_payload(text: str) -> dict[str, str] | None:
    cleaned = _strip_model_text(text)
    candidates = [cleaned]
    match = JSON_RE.search(cleaned)
    if match:
        candidates.append(match.group(0))
    for blob in candidates:
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        headline = str(data.get("catchy_headline") or "").strip()
        layman = str(data.get("layman_summary") or "").strip()
        commentary = str(data.get("commentary") or data.get("text") or "").strip()
        if headline and layman and commentary:
            return {
                "catchy_headline": headline,
                "layman_summary": layman,
                "commentary": commentary,
            }
    return None


def narrative_issues(payload: dict[str, str], evidence: dict) -> list[str]:
    issues = []
    headline = payload.get("catchy_headline") or ""
    layman = payload.get("layman_summary") or ""
    commentary = payload.get("commentary") or ""
    n_words = word_count(headline)
    if n_words < 6 or n_words > 12:
        issues.append(f"headline word count {n_words} outside 6-12")
    n_sent = sentence_count(layman)
    if n_sent < 2 or n_sent > 4:
        issues.append(f"layman sentence count {n_sent} outside 2-4")
    blob = " ".join([headline, layman, commentary])
    bad = fabricated_numbers(blob, evidence)
    if bad:
        issues.append(f"ungrounded numbers: {bad[:8]}")
    return issues


def _request_headers(cfg: dict[str, str]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = cfg.get("api_key") or "kaggle-llm"
    headers["Authorization"] = f"Bearer {key}"
    if cfg.get("kaggle") or "ngrok" in (cfg.get("base_url") or ""):
        headers["ngrok-skip-browser-warning"] = "true"
        headers["User-Agent"] = "datahunter-report-factory"
    return headers


def _base_url_host(cfg: dict[str, str]) -> str:
    return (urlparse(cfg.get("base_url") or "").hostname or "").lower()


def _uses_vllm_chat_template(cfg: dict[str, str]) -> bool:
    """vLLM/Qwen thinking flags are rejected by Groq, LM Studio, and other hosted APIs."""
    if (cfg.get("model") or "").strip() == DEFAULT_KAGGLE_MODEL:
        return True
    host = _base_url_host(cfg)
    if any(marker in host for marker in VLLM_HOST_MARKERS):
        return True
    if host in LOCAL_HOSTS:
        model = (cfg.get("model") or "").lower()
        return "qwen" in model or "vllm" in model
    return False


def _is_gpt_oss(cfg: dict[str, str]) -> bool:
    return "gpt-oss" in (cfg.get("model") or "").lower()


def _apply_provider_fields(
    body: dict[str, Any],
    cfg: dict[str, str],
    section: str | None = None,
) -> None:
    if _uses_vllm_chat_template(cfg):
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if _is_gpt_oss(cfg):
        body["reasoning_effort"] = "low"
        if section == "layer4":
            body["max_tokens"] = max(int(body.get("max_tokens") or 0), GPT_OSS_LAYER4_MAX_TOKENS)


def _numeric_retry_after(response: requests.Response) -> float | None:
    if getattr(response, "status_code", None) != 429:
        return None
    raw = (response.headers or {}).get("Retry-After")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return min(max(value, 0.0), MAX_LLM_RETRY_AFTER_S)


def _usage_tokens(payload: dict[str, Any]) -> tuple[int | None, int | None]:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        return None, None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    try:
        prompt_n = int(prompt) if prompt is not None else None
    except (TypeError, ValueError):
        prompt_n = None
    try:
        completion_n = int(completion) if completion is not None else None
    except (TypeError, ValueError):
        completion_n = None
    return prompt_n, completion_n


def _post_chat_completions(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: tuple[int, int],
) -> str:
    global LLM_ELAPSED_S
    retries = 0
    t0 = time.perf_counter()
    response = None
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=timeout)
        delay = _numeric_retry_after(response)
        if delay is not None:
            retries = 1
            time.sleep(delay)
            response = requests.post(url, headers=headers, json=payload, timeout=timeout)
        latency = time.perf_counter() - t0
        LLM_ELAPSED_S += latency
        response.raise_for_status()
        body = response.json()
        content = str(body["choices"][0]["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        latency = time.perf_counter() - t0
        if response is None:
            LLM_ELAPSED_S += latency
        LLM_CALLS.append({
            "provider_url": url,
            "model": payload.get("model"),
            "http_status": getattr(response, "status_code", None),
            "prompt_tokens": None,
            "completion_tokens": None,
            "tokens_per_sec": None,
            "latency_ms": round(latency * 1000, 1),
            "retries": retries,
            "json_mode": bool(payload.get("response_format")),
            "error": str(exc),
        })
        raise
    latency = time.perf_counter() - t0
    prompt_tokens, completion_tokens = _usage_tokens(body)
    tps = None
    if completion_tokens and latency > 0:
        tps = round(completion_tokens / latency, 2)
    LLM_CALLS.append({
        "provider_url": url,
        "model": payload.get("model"),
        "http_status": getattr(response, "status_code", None),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "tokens_per_sec": tps,
        "latency_ms": round(latency * 1000, 1),
        "retries": retries,
        "json_mode": bool(payload.get("response_format")),
        "error": None,
    })
    return content


def _chat_payload(cfg: dict[str, str], prompt: str, json_mode: bool) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": cfg["model"],
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You write grounded narrative for a research brief. "
                    "Python already computed every metric. Never invent, estimate, or calculate a number. "
                    "Return JSON only with keys catchy_headline, layman_summary, commentary."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    _apply_provider_fields(body, cfg)
    return body


def _call_llm(cfg: dict[str, str], prompt: str, timeout: int) -> str:
    url = f"{cfg['base_url']}/chat/completions"
    headers = _request_headers(cfg)
    last_error: Exception | None = None
    for json_mode in (True, False):
        try:
            return _post_chat_completions(
                url,
                headers,
                _chat_payload(cfg, prompt, json_mode=json_mode),
                timeout=(10, min(int(timeout), 20)),
            )
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    raise RuntimeError(str(last_error) if last_error else "LLM call failed")


def _prompt(evidence: dict) -> str:
    return (
        "Write narrative for this research brief using ONLY numbers that appear in the evidence JSON. "
        "Do not calculate, estimate, or invent any figure. If a value is missing, say n/a. "
        "Do not claim official endorsement.\n\n"
        "Return a JSON object with exactly these keys:\n"
        "- catchy_headline: a punchy, memorable, slightly informal 6-12 word headline "
        "summarizing the biggest takeaway.\n"
        "- layman_summary: 2-4 crisp plain-English sentences for non-experts, zero jargon, "
        "following the pattern: X is likely to happen due to Y reasons, and additionally X is "
        "going to impact Z.\n"
        "- commentary: a short grounded commentary paragraph for the technical reader.\n\n"
        "EVIDENCE:\n"
        + json.dumps(json_safe(evidence), indent=2)
    )


def _progressive_payload(
    cfg: dict[str, str],
    evidence: dict,
    json_mode: bool,
    section: str,
) -> dict[str, Any]:
    product = str(evidence.get("product") or "food_intelligence")
    prompt = progressive.section_user_prompt(evidence, section)
    combined = progressive.section_prompt_text(evidence, section)
    if len(combined) > progressive.MAX_PROMPT_CHARS:
        raise RuntimeError(
            f"{section} prompt is {len(combined)} chars, over the {progressive.MAX_PROMPT_CHARS} char cap"
        )
    body: dict[str, Any] = {
        "model": cfg["model"],
        "temperature": 0.4,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": progressive.system_prompt(product, section)},
            {"role": "user", "content": prompt},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    _apply_provider_fields(body, cfg, section=section)
    return body


def _call_section(cfg: dict[str, str], evidence: dict, section: str, timeout: int) -> str:
    url = f"{cfg['base_url']}/chat/completions"
    headers = _request_headers(cfg)
    last_error: Exception | None = None
    for json_mode in (True, False):
        try:
            return _post_chat_completions(
                url,
                headers,
                _progressive_payload(cfg, evidence, json_mode=json_mode, section=section),
                timeout=(10, min(int(timeout), 60)),
            )
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    raise RuntimeError(str(last_error) if last_error else "LLM call failed")


def _generate_progressive(cfg: dict[str, str], evidence: dict, timeout: int) -> CommentaryResult:
    fallback_copy = progressive.fallback_copy(evidence)
    copy = json.loads(json.dumps(fallback_copy))
    status: dict[str, str] = {}
    llm_sections = 0
    for section in progressive.SECTIONS:
        before = len(LLM_CALLS)
        try:
            raw = _call_section(cfg, evidence, section, timeout)
        except Exception as exc:  # noqa: BLE001
            status[section] = f"fallback: LLM call failed: {exc}"
            _mark_section_calls(before, section, cfg, accepted=False, reason=status[section])
            continue
        parsed = progressive.parse_section_copy(raw, section)
        if not parsed:
            status[section] = "fallback: rejected unstructured LLM section copy"
            _mark_section_calls(before, section, cfg, accepted=False, reason=status[section])
            continue
        issues = progressive.validate_section(parsed, evidence, section, fabricated_numbers)
        if issues:
            status[section] = "fallback: rejected LLM narrative: " + "; ".join(issues)
            _mark_section_calls(before, section, cfg, accepted=False, reason=status[section])
            continue
        copy = progressive.apply_section(copy, parsed, section)
        status[section] = "llm"
        llm_sections += 1
        _mark_section_calls(before, section, cfg, accepted=True, reason=None)

    detail = progressive.section_status_detail(status)
    if llm_sections == 0:
        reasons = [status[s] for s in progressive.SECTIONS if s in status]
        return CommentaryResult(
            text=progressive.flatten_commentary(fallback_copy),
            source="fallback",
            grounded=True,
            detail=detail or (reasons[0] if reasons else "deterministic fallback"),
            catchy_headline=fallback_copy["headline"],
            layman_summary=fallback_copy["layer1_whats_coming"],
            report_copy=fallback_copy,
        )
    return CommentaryResult(
        text=progressive.flatten_commentary(copy),
        source="llm",
        grounded=True,
        detail=detail,
        catchy_headline=copy["headline"],
        layman_summary=copy["layer1_whats_coming"],
        report_copy=copy,
    )


def _mark_section_calls(start: int, section: str, cfg: dict[str, str], *, accepted: bool, reason: str | None) -> None:
    for row in LLM_CALLS[start:]:
        row["section"] = section
        row["provider"] = cfg.get("provider") or cfg.get("base_url")
        row["model"] = cfg.get("model") or row.get("model")
        row["accepted"] = accepted
        row["rejection_reason"] = reason


def _commentary_used_llm(result: CommentaryResult) -> bool:
    if (result.source or "").startswith("llm"):
        return True
    detail = result.detail or ""
    return any(f"{name}=llm" in detail.replace(" ", "") for name in ("headline_layer1", "layer2", "layer3", "layer4"))


def _generate_with_cfg(cfg: dict[str, str], evidence: dict, timeout: int | None) -> CommentaryResult:
    progressive_mode = bool(evidence.get("backtest") or evidence.get("forward_calls"))
    wait = timeout if timeout is not None else (60 if progressive_mode else 20)
    if progressive_mode:
        return _generate_progressive(cfg, evidence, wait)
    fallback = fallback_narrative(evidence)
    try:
        raw = _call_llm(cfg, _prompt(evidence), wait)
    except Exception as exc:  # noqa: BLE001
        fallback.detail = f"LLM call failed: {exc}"
        return fallback
    parsed = parse_narrative_payload(raw)
    if not parsed:
        text = _strip_model_text(raw)
        bad = fabricated_numbers(text, evidence)
        if bad or not text:
            fallback.detail = f"rejected ungrounded or empty LLM text: {bad[:8]}"
            return fallback
        fallback.detail = "LLM returned unstructured text; used deterministic headline and layman summary"
        return CommentaryResult(
            text=text,
            source="llm",
            grounded=True,
            detail=fallback.detail,
            catchy_headline=fallback.catchy_headline,
            layman_summary=fallback.layman_summary,
        )
    issues = narrative_issues(parsed, evidence)
    if issues:
        fallback.detail = "rejected LLM narrative: " + "; ".join(issues)
        return fallback
    return CommentaryResult(
        text=parsed["commentary"],
        source="llm",
        grounded=True,
        detail="ok",
        catchy_headline=parsed["catchy_headline"],
        layman_summary=parsed["layman_summary"],
    )


def generate_commentary(evidence: dict, timeout: int | None = None) -> CommentaryResult:
    reset_llm_calls()
    fallback = fallback_narrative(evidence)
    cfg = llm_config()
    if not llm_configured(cfg):
        fb = fallback_llm_config()
        if fb:
            result = _generate_with_cfg(fb, evidence, timeout)
            if _commentary_used_llm(result):
                result.detail = (result.detail or "") + f"; provider fallback: {fb['model']}"
                return result
        fallback.detail = "LLM endpoint unset"
        return fallback

    result = _generate_with_cfg(cfg, evidence, timeout)
    if _commentary_used_llm(result):
        return result
    fb = fallback_llm_config()
    if fb and fb.get("base_url") != cfg.get("base_url"):
        second = _generate_with_cfg(fb, evidence, timeout)
        if _commentary_used_llm(second):
            second.detail = (second.detail or "") + f"; provider fallback: {fb['model']}"
            return second
        result.detail = (result.detail or "") + f"; fallback provider also failed: {second.detail}"
    return result
