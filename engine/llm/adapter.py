"""Optional OpenAI-compatible commentary adapter.

Python computes every metric. The LLM may only write grounded interpretation
that references those values. When LLM_API_KEY is unset, a deterministic
fallback is used. Fabricated numbers fail closed to the fallback.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

import requests

from engine.analytics.helpers import json_safe

NUMBER_RE = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?")


@dataclass
class CommentaryResult:
    text: str
    source: str  # llm | fallback
    grounded: bool
    detail: str = ""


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
        out.add(_norm_num(obj))
        # also accept common rounded forms
        if isinstance(obj, float):
            for d in (0, 1, 2, 3):
                out.add(_norm_num(round(obj, d)))
        return
    if isinstance(obj, str):
        for m in NUMBER_RE.findall(obj):
            out.add(_norm_num(m))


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


def fallback_commentary(evidence: dict) -> str:
    counts = evidence.get("signal_counts") or {}
    headline = evidence.get("headline") or "Deterministic summary of this run."
    bits = [headline]
    if counts:
        bits.append(
            "Signals: "
            + ", ".join(f"{k} {v}" for k, v in counts.items() if k != "total")
            + f" (total {counts.get('total', 'n/a')})."
        )
    top = evidence.get("top_signals") or []
    if top:
        bits.append("Highest pressure: " + "; ".join(
            f"{r.get('commodity')} ({r.get('signal')}, score {r.get('pressure_score')})" for r in top[:3]
        ) + ".")
    bits.append("All figures above were computed in Python from source snapshots. Missing values are n/a.")
    return " ".join(bits)


def generate_commentary(evidence: dict, timeout: int = 30) -> CommentaryResult:
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    fallback = fallback_commentary(evidence)
    if not api_key:
        return CommentaryResult(text=fallback, source="fallback", grounded=True, detail="LLM_API_KEY unset")

    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    prompt = (
        "You write a short grounded commentary for a research brief. "
        "Use ONLY numbers that appear in the evidence JSON. Do not calculate, estimate, "
        "or invent any figure. If a value is missing, say n/a. "
        "Do not claim official endorsement.\n\nEVIDENCE:\n"
        + json.dumps(json_safe(evidence), indent=2)
    )
    try:
        r = requests.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": "Grounded commentary only. Never invent numbers."},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=timeout,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # noqa: BLE001
        return CommentaryResult(text=fallback, source="fallback", grounded=True, detail=f"LLM call failed: {exc}")

    bad = fabricated_numbers(text, evidence)
    if bad:
        return CommentaryResult(
            text=fallback,
            source="fallback",
            grounded=True,
            detail=f"rejected ungrounded numbers: {bad[:8]}",
        )
    return CommentaryResult(text=text, source="llm", grounded=True, detail="ok")
