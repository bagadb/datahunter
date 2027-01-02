"""Per-report harness configuration with defaults and persistence."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from engine.product import list_products, load_config
from harness.db import HarnessDB

FOOD_SOURCES = [
    {"id": "agmarknet", "label": "Agmarknet wholesale mandi"},
    {"id": "mospi_cpi", "label": "MoSPI CPI"},
    {"id": "cpi_weights", "label": "CPI item weights"},
    {"id": "cckp", "label": "World Bank rainfall"},
    {"id": "data_gov_in", "label": "data.gov.in snapshot"},
]
TRADE_SOURCES = [
    {"id": "paradip", "label": "Paradip daily PDF"},
    {"id": "jnpa", "label": "JNPA daily status"},
    {"id": "mangalore", "label": "New Mangalore vessel PDF"},
    {"id": "chennai", "label": "Chennai vessel reports"},
    {"id": "deendayal", "label": "Deendayal berthing JSON"},
    {"id": "coal", "label": "Coal monthly statistics"},
    {"id": "steel", "label": "Steel monthly summary"},
    {"id": "grid_india", "label": "Grid-India daily files"},
]


def source_catalog(product: str) -> list[dict[str, str]]:
    if product == "trade_intelligence":
        return list(TRADE_SOURCES)
    return list(FOOD_SOURCES)


def default_config(product: str) -> dict[str, Any]:
    sources = {row["id"]: True for row in source_catalog(product)}
    meta = load_config(product)
    return {
        "product": product,
        "name": meta.get("name") or product,
        "short_name": meta.get("short_name") or product,
        "sources": sources,
        "schedule_enabled": True,
        "schedule_time": "07:00",
        "timezone": "Asia/Kolkata",
        "llm_provider": "lmstudio",
        "llm_base_url": "http://localhost:1234/v1",
        "llm_model": "gemma-4-12b-it-uncensored-heretic",
        "llm_fallback_enabled": True,
        "llm_fallback_provider": "groq",
        "llm_fallback_base_url": "https://api.groq.com/openai/v1",
        "llm_fallback_model": "openai/gpt-oss-120b",
        "auto_publish": False,
        "offline": False,
        "mode": "both",
    }


def merge_config(product: str, stored: dict[str, Any] | None) -> dict[str, Any]:
    cfg = default_config(product)
    if not stored:
        return cfg
    merged = deepcopy(cfg)
    for key, value in stored.items():
        if key == "sources" and isinstance(value, dict):
            merged["sources"].update({k: bool(v) for k, v in value.items()})
        elif key in merged:
            merged[key] = value
    return merged


def load_product_config(db: HarnessDB, product: str) -> dict[str, Any]:
    return merge_config(product, db.load_config(product))


def save_product_config(db: HarnessDB, product: str, payload: dict[str, Any]) -> dict[str, Any]:
    current = load_product_config(db, product)
    incoming = payload or {}
    if "sources" in incoming and isinstance(incoming["sources"], dict):
        current["sources"].update({k: bool(v) for k, v in incoming["sources"].items()})
    for key in (
        "schedule_enabled", "schedule_time", "llm_provider", "llm_base_url", "llm_model",
        "llm_fallback_enabled", "llm_fallback_base_url", "llm_fallback_model",
        "auto_publish", "offline", "mode",
    ):
        if key in incoming:
            current[key] = incoming[key]
    current["schedule_enabled"] = bool(current.get("schedule_enabled"))
    current["auto_publish"] = bool(current.get("auto_publish"))
    current["offline"] = bool(current.get("offline"))
    current["llm_fallback_enabled"] = bool(current.get("llm_fallback_enabled"))
    db.save_config(product, current)
    return current


def ensure_defaults(db: HarnessDB) -> None:
    for product in list_products():
        if db.load_config(product) is None:
            db.save_config(product, default_config(product))
