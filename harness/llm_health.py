"""Probe LM Studio and the Groq fallback without sending a completion."""
from __future__ import annotations

import os
from typing import Any

import requests

from engine.llm.adapter import fallback_llm_config, llm_config
from harness.clock import iso


def _probe(base_url: str, api_key: str | None, timeout: float = 2.5) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/models"
    headers = {"Authorization": f"Bearer {api_key or 'lm-studio'}"}
    t0 = __import__("time").perf_counter()
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        latency_ms = round((__import__("time").perf_counter() - t0) * 1000, 1)
        models = []
        loaded = []
        context_size = None
        if response.ok:
            payload = response.json() if response.content else {}
            for row in payload.get("data") or []:
                if isinstance(row, dict) and row.get("id"):
                    models.append(row["id"])
        native = _native_models(base_url, timeout)
        if native:
            loaded = native.get("loaded") or []
            context_size = native.get("context_size")
            if native.get("models"):
                models = native["models"]
        return {
            "reachable": response.status_code == 200,
            "status_code": response.status_code,
            "models": models[:12],
            "loaded_models": loaded[:12],
            "model_loaded": bool(loaded or models),
            "context_size": context_size,
            "latency_ms": latency_ms,
            "error": None if response.ok else f"HTTP {response.status_code}",
            "checked_at": iso(),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "reachable": False,
            "status_code": None,
            "models": [],
            "loaded_models": [],
            "model_loaded": False,
            "context_size": None,
            "latency_ms": round((__import__("time").perf_counter() - t0) * 1000, 1),
            "error": str(exc),
            "checked_at": iso(),
        }


def _native_models(base_url: str, timeout: float) -> dict[str, Any] | None:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    try:
        response = requests.get(root + "/api/v0/models", timeout=timeout)
        if not response.ok:
            return None
        payload = response.json() if response.content else {}
        rows = payload.get("data") or payload.get("models") or []
        models = []
        loaded = []
        context_size = None
        for row in rows:
            if not isinstance(row, dict):
                continue
            mid = row.get("id") or row.get("path") or row.get("model")
            if mid:
                models.append(mid)
            state = str(row.get("state") or row.get("status") or "").lower()
            if state in {"loaded", "idle", "ready"} or row.get("loaded") is True:
                loaded.append(mid)
            ctx = row.get("max_context_length") or row.get("loaded_context_length") or row.get("context_length")
            if ctx and context_size is None:
                context_size = ctx
        return {"models": models, "loaded": loaded, "context_size": context_size}
    except Exception:
        return None


def llm_status(report_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    report_cfg = report_cfg or {}
    primary = {
        "provider": report_cfg.get("llm_provider") or "lmstudio",
        "base_url": report_cfg.get("llm_base_url") or "http://localhost:1234/v1",
        "model": report_cfg.get("llm_model") or "gemma-4-12b-it-uncensored-heretic",
        "api_key": os.environ.get("DATAHUNTER_LLM_API_KEY") or "lm-studio",
    }
    probed = _probe(primary["base_url"], primary["api_key"])
    fallback_cfg = None
    fallback_probe = {
        "reachable": False,
        "error": "Groq key unset (GROQ_API_KEY). Fallback stays unused until a key is provided.",
        "checked_at": iso(),
        "models": [],
    }
    if report_cfg.get("llm_fallback_enabled", True):
        fallback_cfg = fallback_llm_config() or {
            "base_url": report_cfg.get("llm_fallback_base_url") or "https://api.groq.com/openai/v1",
            "model": report_cfg.get("llm_fallback_model") or "openai/gpt-oss-120b",
            "api_key": os.environ.get("GROQ_API_KEY") or os.environ.get("DATAHUNTER_LLM_FALLBACK_API_KEY") or "",
            "provider": "groq",
        }
        if fallback_cfg.get("api_key"):
            fallback_probe = _probe(fallback_cfg["base_url"], fallback_cfg["api_key"])
    env_cfg = llm_config()
    return {
        "primary": {**primary, **probed, "api_key": None},
        "fallback": {
            "provider": "groq",
            "base_url": (fallback_cfg or {}).get("base_url") or report_cfg.get("llm_fallback_base_url"),
            "model": (fallback_cfg or {}).get("model") or report_cfg.get("llm_fallback_model"),
            "configured": bool((fallback_cfg or {}).get("api_key")),
            **fallback_probe,
        },
        "active_engine_config": {
            "base_url": env_cfg.get("base_url"),
            "model": env_cfg.get("model"),
            "provider": env_cfg.get("provider"),
        },
        "why": (
            "LM Studio is reachable."
            if probed.get("reachable")
            else (
                "LM Studio is not reachable at "
                + primary["base_url"]
                + ". Commentary will use Groq if a key is set, otherwise the deterministic fallback."
            )
        ),
    }
