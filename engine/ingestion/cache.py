"""Raw API snapshot cache, keyed by run date so every report is auditable."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def request_key(url: str, params: dict | None = None) -> str:
    payload = url + json.dumps(params or {}, sort_keys=True, default=str)
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


class SnapshotCache:
    def __init__(self, cache_dir: Path | None):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def json_path(self, url: str, params: dict | None = None) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / f"{request_key(url, params)}.json"

    def bytes_path(self, url: str, filename: str | None = None) -> Path | None:
        if not self.cache_dir:
            return None
        name = filename or url.rsplit("/", 1)[-1] or request_key(url)
        return self.cache_dir / name

    def read_json(self, url: str, params: dict | None = None) -> Any | None:
        path = self.json_path(url, params)
        if path and path.exists():
            return json.loads(path.read_text())
        return None

    def write_json(self, url: str, params: dict | None, data: Any, resolved_url: str | None = None) -> None:
        path = self.json_path(url, params)
        if not path:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, dict):
            payload = {"_url": resolved_url or url, "_params": params or {}, **data}
        else:
            payload = {"_url": resolved_url or url, "_params": params or {}, "_data": data}
        path.write_text(json.dumps(payload, default=str))

    def read_bytes(self, url: str, filename: str | None = None) -> bytes | None:
        path = self.bytes_path(url, filename)
        if path and path.exists():
            return path.read_bytes()
        return None

    def write_bytes(self, url: str, content: bytes, filename: str | None = None) -> None:
        path = self.bytes_path(url, filename)
        if not path:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def unwrap_json(self, cached: Any) -> Any:
        """Return the original API body from a snapshot written by write_json."""
        if isinstance(cached, dict) and "_data" in cached and set(cached) <= {"_url", "_params", "_data"}:
            return cached["_data"]
        if isinstance(cached, dict):
            return {k: v for k, v in cached.items() if k not in ("_url", "_params")}
        return cached
