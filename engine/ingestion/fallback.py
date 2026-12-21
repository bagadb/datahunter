"""Map live-fetch fallbacks onto source freshness without pretending the live pull succeeded."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.ingestion.freshness import FreshnessTracker
from engine.ingestion.http import HttpClient
from engine.paths import ROOT

FIXTURE_DIRS = {
    "food_intelligence": ROOT / "tests" / "fixtures" / "food_intelligence",
    "trade_intelligence": ROOT / "tests" / "fixtures" / "trade_intelligence",
}

SOURCE_MATCH = {
    "agmarknet": ("agmarknet.gov.in",),
    "mospi_cpi": ("mospi.gov.in/api/cpi", "getcpidata"),
    "cpi_weights": ("annex_5.3", "annex_5"),
    "cckp": ("cckp",),
    "data_gov_in": ("data.gov.in",),
    "paradip": ("paradip",),
    "jnpa": ("jnpa", "jnport", "daily_status"),
    "mangalore": ("mangalore",),
    "chennai": ("chennai",),
    "deendayal": ("deendayal",),
    "coal": ("coal.gov.in", "coal"),
    "steel": ("steel.gov.in", "steel"),
    "grid_india": ("grid-india", "grid"),
}


def fallback_fixture_dir(product: str) -> Path:
    return FIXTURE_DIRS.get(product, ROOT / "tests" / "fixtures" / product)


def source_for_url(url: str) -> str | None:
    hay = (url or "").lower()
    for source, needles in SOURCE_MATCH.items():
        if any(n.lower() in hay for n in needles):
            return source
    return None


def annotate_freshness(freshness: FreshnessTracker, http: HttpClient) -> dict[str, Any]:
    """Stamp fallback/stale metadata onto recorded sources. Live success stays live."""
    summary = http.ingestion_summary()
    by_source: dict[str, list[dict[str, Any]]] = {}
    for event in summary.get("fallbacks") or []:
        source = source_for_url(str(event.get("url") or ""))
        if not source:
            continue
        by_source.setdefault(source, []).append(event)

    recorded = freshness.as_dict()
    for source, row in recorded.items():
        events = by_source.get(source) or []
        if events:
            reasons = [str(e.get("reason") or "") for e in events if e.get("reason")]
            freshness.annotate(
                source,
                live_ok=False,
                fallback="fixture",
                stale=True,
                fetch_status="fallback_fixture",
                live_error=reasons[0] if reasons else "live fetch failed",
                fallback_count=len(events),
            )
        elif row.get("ok"):
            freshness.annotate(source, live_ok=True, fallback=None, stale=False, fetch_status="live")
        else:
            freshness.annotate(source, live_ok=False, fallback=None, stale=True, fetch_status="failed")
    return summary
