"""HTTP client with retry/backoff for 429 and 5xx, snapshot caching, and offline fixtures."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from engine.ingestion.cache import SnapshotCache

DEFAULT_UA = "data-hunter-report-factory/0.1 (research; contact via data-hunter)"


class FetchError(RuntimeError):
    pass


class FixtureStore:
    """Maps live request URLs to files under an offline fixture directory."""

    def __init__(self, root: Path):
        self.root = Path(root)
        index_path = self.root / "index.json"
        if not index_path.exists():
            raise FileNotFoundError(f"offline fixtures missing index.json: {index_path}")
        self.index = json.loads(index_path.read_text())

    @staticmethod
    def key(url: str, params: dict | None = None) -> str:
        if not params:
            return url
        items = []
        for k in sorted(params):
            v = params[k]
            items.append((k, "" if v is None else str(v)))
        return url + "?" + urlencode(items)

    def lookup_bytes(self, url: str, params: dict | None = None) -> bytes:
        key = self.key(url, params)
        rel = self.index.get(key) or self.index.get(url)
        if rel is None:
            raise FetchError(f"No offline fixture for {key}")
        path = self.root / rel
        if not path.exists():
            raise FetchError(f"Fixture file missing: {path}")
        return path.read_bytes()

    def lookup_json(self, url: str, params: dict | None = None) -> Any:
        return json.loads(self.lookup_bytes(url, params).decode())

    def lookup_post_bytes(self, url: str, payload: dict | None = None) -> bytes:
        key = "POST " + self.key(url, payload)
        rel = self.index.get(key) or self.index.get(url)
        if rel is None:
            raise FetchError(f"No offline fixture for {key}")
        path = self.root / rel
        if not path.exists():
            raise FetchError(f"Fixture file missing: {path}")
        return path.read_bytes()


class HttpClient:
    def __init__(
        self,
        cache: SnapshotCache | None = None,
        fixtures: FixtureStore | None = None,
        user_agent: str = DEFAULT_UA,
        session: requests.Session | None = None,
        sleeper=time.sleep,
    ):
        self.cache = cache or SnapshotCache(None)
        self.fixtures = fixtures
        self.sleeper = sleeper
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        self.calls = 0
        self.failures = 0

    def get_json(
        self,
        url: str,
        params: dict | None = None,
        retries: int = 6,
        timeout: int = 60,
        backoff: float = 2.0,
        use_cache: bool = True,
    ) -> Any:
        if use_cache:
            cached = self.cache.read_json(url, params)
            if cached is not None:
                return self.cache.unwrap_json(cached)
        if self.fixtures is not None:
            data = self.fixtures.lookup_json(url, params)
            self.cache.write_json(url, params, data, resolved_url=FixtureStore.key(url, params))
            self.calls += 1
            return data
        data, resolved = self._request_json(url, params, retries, timeout, backoff)
        self.cache.write_json(url, params, data, resolved_url=resolved)
        return data

    def get_bytes(
        self,
        url: str,
        params: dict | None = None,
        retries: int = 5,
        timeout: int = 120,
        backoff: float = 2.0,
        filename: str | None = None,
        use_cache: bool = True,
    ) -> bytes:
        if use_cache:
            cached = self.cache.read_bytes(url, filename)
            if cached is not None:
                return cached
        if self.fixtures is not None:
            content = self.fixtures.lookup_bytes(url, params)
            self.cache.write_bytes(url, content, filename)
            self.calls += 1
            return content
        content = self._request_bytes(url, params, retries, timeout, backoff)
        self.cache.write_bytes(url, content, filename)
        return content

    def get_text(
        self,
        url: str,
        params: dict | None = None,
        retries: int = 5,
        timeout: int = 60,
        backoff: float = 2.0,
        filename: str | None = None,
    ) -> str:
        return self.get_bytes(url, params, retries, timeout, backoff, filename).decode("utf-8", errors="replace")

    def post_json(
        self,
        url: str,
        payload: dict | None = None,
        retries: int = 5,
        timeout: int = 60,
        backoff: float = 2.0,
    ) -> Any:
        cache_key = "POST " + FixtureStore.key(url, payload)
        cached = self.cache.read_json(cache_key, None)
        if cached is not None:
            return self.cache.unwrap_json(cached)
        if self.fixtures is not None:
            data = json.loads(self.fixtures.lookup_post_bytes(url, payload).decode())
            self.cache.write_json(cache_key, None, data, resolved_url=cache_key)
            self.calls += 1
            return data
        data = self._request_post_json(url, payload or {}, retries, timeout, backoff)
        self.cache.write_json(cache_key, None, data, resolved_url=url)
        return data

    def _retry_after(self, response: requests.Response, attempt: int, backoff: float) -> float:
        header = response.headers.get("Retry-After")
        if header:
            try:
                return max(float(header), 0.5)
            except ValueError:
                pass
        return backoff * (2 ** attempt)

    def _request_json(self, url, params, retries, timeout, backoff):
        last = None
        for attempt in range(retries):
            self.calls += 1
            try:
                r = self.session.get(url, params=params, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    self.sleeper(self._retry_after(r, attempt, backoff))
                    continue
                if r.status_code != 200:
                    self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}: {r.text[:200]}")
                return r.json(), r.url
            except requests.exceptions.SSLError as e:
                last = repr(e)
                try:
                    r = self.session.get(url, params=params, timeout=timeout, verify=False)
                    if r.status_code == 200:
                        return r.json(), r.url
                except (requests.Timeout, requests.ConnectionError, ValueError) as inner:
                    last = repr(inner)
                self.sleeper(backoff * (2 ** attempt))
            except (requests.Timeout, requests.ConnectionError, ValueError) as e:
                last = repr(e)
                self.sleeper(backoff * (2 ** attempt))
        self.failures += 1
        raise FetchError(f"Failed after {retries} tries: {url} ({last})")

    def _request_bytes(self, url, params, retries, timeout, backoff) -> bytes:
        last = None
        for attempt in range(retries):
            self.calls += 1
            try:
                r = self.session.get(url, params=params, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    self.sleeper(self._retry_after(r, attempt, backoff))
                    continue
                if r.status_code != 200:
                    self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}")
                return r.content
            except requests.exceptions.SSLError as e:
                last = repr(e)
                try:
                    r = self.session.get(url, params=params, timeout=timeout, verify=False)
                    if r.status_code == 200:
                        return r.content
                except (requests.Timeout, requests.ConnectionError) as inner:
                    last = repr(inner)
                self.sleeper(backoff * (2 ** attempt))
            except (requests.Timeout, requests.ConnectionError) as e:
                last = repr(e)
                self.sleeper(backoff * (2 ** attempt))
        self.failures += 1
        raise FetchError(f"Failed after {retries} tries: {url} ({last})")

    def _request_post_json(self, url, payload, retries, timeout, backoff):
        last = None
        for attempt in range(retries):
            self.calls += 1
            try:
                r = self.session.post(url, json=payload, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    self.sleeper(self._retry_after(r, attempt, backoff))
                    continue
                if r.status_code != 200:
                    self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}: {r.text[:200]}")
                return r.json()
            except (requests.Timeout, requests.ConnectionError, ValueError) as e:
                last = repr(e)
                self.sleeper(backoff * (2 ** attempt))
        self.failures += 1
        raise FetchError(f"Failed after {retries} tries: POST {url} ({last})")
