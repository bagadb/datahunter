"""Per-run context passed to every product plugin."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from engine.ingestion.freshness import FreshnessTracker
from engine.ingestion.http import HttpClient
from engine.storage.sqlite import Store


@dataclass
class RunContext:
    product: str
    config: dict
    run_date: date
    mode: str
    workdir: Path
    output_dir: Path
    snapshot_dir: Path
    http: HttpClient
    store: Store
    freshness: FreshnessTracker
    offline_fixtures: Path | None = None
    extras: dict[str, Any] = field(default_factory=dict)
    enabled_sources: dict[str, bool] | None = None

    def source_enabled(self, name: str) -> bool:
        if not self.enabled_sources:
            return True
        aliases = {"grid": "grid_india", "grid_india": "grid"}
        if name in self.enabled_sources:
            return bool(self.enabled_sources[name])
        alt = aliases.get(name)
        if alt and alt in self.enabled_sources:
            return bool(self.enabled_sources[alt])
        return True

    @property
    def run_id(self) -> str:
        return self.run_date.isoformat()
