"""Track last-updated timestamps for every source used in a run."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class SourceFreshness:
    source: str
    endpoint: str | None = None
    last_updated: str | None = None
    fetched_at: str = field(default_factory=utc_now)
    ok: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "endpoint": self.endpoint,
            "last_updated": self.last_updated,
            "fetched_at": self.fetched_at,
            "ok": self.ok,
            **self.detail,
        }


class FreshnessTracker:
    def __init__(self) -> None:
        self._rows: dict[str, SourceFreshness] = {}

    def record(
        self,
        source: str,
        *,
        endpoint: str | None = None,
        last_updated: str | None = None,
        ok: bool = False,
        **detail: Any,
    ) -> SourceFreshness:
        row = SourceFreshness(
            source=source,
            endpoint=endpoint,
            last_updated=last_updated,
            ok=ok,
            detail=detail,
        )
        self._rows[source] = row
        return row

    def annotate(self, source: str, **detail: Any) -> SourceFreshness | None:
        row = self._rows.get(source)
        if row is None:
            return None
        row.detail.update(detail)
        return row

    def as_dict(self) -> dict[str, dict]:
        return {k: v.as_dict() for k, v in self._rows.items()}

    def as_list(self) -> list[dict]:
        return [v.as_dict() for v in self._rows.values()]
