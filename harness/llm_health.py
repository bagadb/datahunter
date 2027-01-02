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
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        ok = response.status_code < 500
        models = []
        if response.ok:
            payload = response.json() if response.content else {}
            for row in payload.get("data") or []:
                if isinstance(row, dict) and row.get("id"):
                    models.append(row["id"])
        return {
            "reachable": ok and response.status_code != 404 or response.status_code == 200,
            "status_code": response.status_code,
            "models": models[:12],
            "error": None if response.ok else f"HTTP {response.status_code}",
            "checked_at": iso(),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "reachable": False,
            "status_code": None,
            "models": [],
            "error": str(exc),
            "checked_at": iso(),
        }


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
