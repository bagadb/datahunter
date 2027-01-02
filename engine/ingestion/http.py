"""HTTP client with bounded timeouts, one retry, snapshot caching, and fixture fallback."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import requests

from engine.ingestion.cache import SnapshotCache

DEFAULT_UA = "data-hunter-report-factory/0.1 (research; contact via data-hunter)"

# Strict bounds so a slow Indian government or port feed cannot stall a CI job.
# The local harness sets DATAHUNTER_HTTP_PROFILE=local for a home-PC budget.
CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 20
DEFAULT_TIMEOUT = (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)
MAX_ATTEMPTS = 2  # initial try + at most 1 retry
DEFAULT_BACKOFF_S = 0.5
MAX_RETRY_AFTER_S = 2.0
HOST_FAILURE_THRESHOLD = 2
LOCAL_CONNECT_TIMEOUT_S = 20
LOCAL_READ_TIMEOUT_S = 45
LOCAL_MAX_RETRY_AFTER_S = 20.0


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

    def has(self, url: str, params: dict | None = None) -> bool:
        key = self.key(url, params)
        return key in self.index or url in self.index

    def has_post(self, url: str, payload: dict | None = None) -> bool:
        key = "POST " + self.key(url, payload)
        return key in self.index or url in self.index


def http_profile() -> str:
    return (os.environ.get("DATAHUNTER_HTTP_PROFILE") or "").strip().lower()


def timeout_budget() -> tuple[float, float, float]:
    if http_profile() == "local":
        return LOCAL_CONNECT_TIMEOUT_S, LOCAL_READ_TIMEOUT_S, LOCAL_MAX_RETRY_AFTER_S
    return CONNECT_TIMEOUT_S, READ_TIMEOUT_S, MAX_RETRY_AFTER_S


def bound_timeout(timeout: int | float | tuple | None = None) -> tuple[float, float]:
    """Clamp any caller timeout to the connect/read budget for this profile."""
    connect_cap, read_cap, _retry = timeout_budget()
    if timeout is None:
        return (connect_cap, read_cap)
    if isinstance(timeout, (tuple, list)) and len(timeout) == 2:
        connect = min(float(timeout[0]), connect_cap)
        read = min(float(timeout[1]), read_cap)
        return (connect, read)
    value = min(float(timeout), read_cap)
    return (min(connect_cap, value), value)


def bound_attempts(retries: int | None = None) -> int:
    if retries is None:
        return MAX_ATTEMPTS
    return max(1, min(int(retries), MAX_ATTEMPTS))


def bound_backoff(backoff: float | None = None) -> float:
    if backoff is None:
        return DEFAULT_BACKOFF_S
    return max(0.0, min(float(backoff), DEFAULT_BACKOFF_S))


class HttpClient:
    def __init__(
        self,
        cache: SnapshotCache | None = None,
        fixtures: FixtureStore | None = None,
        fallback_fixtures: FixtureStore | None = None,
        user_agent: str = DEFAULT_UA,
        session: requests.Session | None = None,
        sleeper=time.sleep,
    ):
        self.cache = cache or SnapshotCache(None)
        self.fixtures = fixtures
        self.fallback_fixtures = fallback_fixtures
        self.sleeper = sleeper
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        self.calls = 0
        self.failures = 0
        self.fallback_events: list[dict[str, Any]] = []
        self.request_log: list[dict[str, Any]] = []
        self._host_failures: dict[str, int] = {}
        self._open_hosts: set[str] = set()
        self._lock = threading.Lock()

    def _log_request(
        self,
        url: str,
        *,
        mode: str,
        status: int | None,
        nbytes: int,
        latency_ms: float,
        retries: int = 0,
        http_429: int = 0,
        error: str | None = None,
    ) -> None:
        row = {
            "url": url,
            "mode": mode,
            "http_status": status,
            "bytes": int(nbytes or 0),
            "latency_ms": round(float(latency_ms), 1),
            "retries": int(retries),
            "http_429": int(http_429),
            "error": error,
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with self._lock:
            self.request_log.append(row)

    def source_stats(self) -> list[dict[str, Any]]:
        from engine.ingestion.fallback import source_for_url

        grouped: dict[str, dict[str, Any]] = {}
        with self._lock:
            rows = list(self.request_log)
        for row in rows:
            source = source_for_url(str(row.get("url") or "")) or "other"
            bucket = grouped.setdefault(source, {
                "source": source,
                "requests": 0,
                "retries": 0,
                "http_429": 0,
                "bytes": 0,
                "latency_ms": 0.0,
                "modes": {},
                "statuses": {},
                "last_status": None,
                "fetched_at": None,
                "errors": [],
            })
            bucket["requests"] += 1
            bucket["retries"] += int(row.get("retries") or 0)
            bucket["http_429"] += int(row.get("http_429") or 0)
            bucket["bytes"] += int(row.get("bytes") or 0)
            bucket["latency_ms"] += float(row.get("latency_ms") or 0)
            mode = str(row.get("mode") or "unknown")
            bucket["modes"][mode] = bucket["modes"].get(mode, 0) + 1
            status = row.get("http_status")
            if status is not None:
                key = str(status)
                bucket["statuses"][key] = bucket["statuses"].get(key, 0) + 1
                bucket["last_status"] = status
            bucket["fetched_at"] = row.get("fetched_at") or bucket["fetched_at"]
            if row.get("error"):
                bucket["errors"].append(row["error"])
        out = []
        for bucket in grouped.values():
            n = max(bucket["requests"], 1)
            bucket["latency_ms_avg"] = round(bucket["latency_ms"] / n, 1)
            bucket["latency_ms"] = round(bucket["latency_ms"], 1)
            bucket["errors"] = bucket["errors"][:5]
            out.append(bucket)
        return sorted(out, key=lambda r: r["source"])

    def ingestion_summary(self) -> dict[str, Any]:
        with self._lock:
            events = list(self.fallback_events)
            open_hosts = sorted(self._open_hosts)
        return {
            "timeouts": {"connect_s": CONNECT_TIMEOUT_S, "read_s": READ_TIMEOUT_S},
            "max_attempts": MAX_ATTEMPTS,
            "live_failures": len(events),
            "fallbacks": events,
            "circuit_open_hosts": open_hosts,
            "requests": list(self.request_log),
            "source_stats": self.source_stats(),
        }

    def get_json(
        self,
        url: str,
        params: dict | None = None,
        retries: int = MAX_ATTEMPTS,
        timeout: int | tuple | None = None,
        backoff: float = DEFAULT_BACKOFF_S,
        use_cache: bool = True,
    ) -> Any:
        if use_cache:
            cached = self.cache.read_json(url, params)
            if cached is not None:
                data = self.cache.unwrap_json(cached)
                self._log_request(url, mode="cache", status=None, nbytes=len(json.dumps(data, default=str)), latency_ms=0)
                return data
        if self.fixtures is not None:
            data = self.fixtures.lookup_json(url, params)
            self.cache.write_json(url, params, data, resolved_url=FixtureStore.key(url, params))
            self._count_call()
            self._log_request(url, mode="fixture", status=None, nbytes=len(json.dumps(data, default=str)), latency_ms=0)
            return data
        t0 = time.perf_counter()
        try:
            data, resolved = self._request_json(
                url, params, bound_attempts(retries), bound_timeout(timeout), bound_backoff(backoff)
            )
            n429 = self._take_429()
            self._log_request(
                url, mode="live", status=200, nbytes=len(json.dumps(data, default=str)),
                latency_ms=(time.perf_counter() - t0) * 1000, retries=n429, http_429=n429,
            )
        except FetchError as exc:
            data = self._fallback_json(url, params, str(exc))
            resolved = FixtureStore.key(url, params)
            self._log_request(
                url, mode="fallback_fixture", status=None, nbytes=len(json.dumps(data, default=str)),
                latency_ms=(time.perf_counter() - t0) * 1000, error=str(exc),
            )
        self.cache.write_json(url, params, data, resolved_url=resolved)
        return data

    def get_bytes(
        self,
        url: str,
        params: dict | None = None,
        retries: int = MAX_ATTEMPTS,
        timeout: int | tuple | None = None,
        backoff: float = DEFAULT_BACKOFF_S,
        filename: str | None = None,
        use_cache: bool = True,
    ) -> bytes:
        if use_cache:
            cached = self.cache.read_bytes(url, filename)
            if cached is not None:
                self._log_request(url, mode="cache", status=None, nbytes=len(cached), latency_ms=0)
                return cached
        if self.fixtures is not None:
            content = self.fixtures.lookup_bytes(url, params)
            self.cache.write_bytes(url, content, filename)
            self._count_call()
            self._log_request(url, mode="fixture", status=None, nbytes=len(content), latency_ms=0)
            return content
        t0 = time.perf_counter()
        try:
            content = self._request_bytes(
                url, params, bound_attempts(retries), bound_timeout(timeout), bound_backoff(backoff)
            )
            n429 = self._take_429()
            self._log_request(url, mode="live", status=200, nbytes=len(content), latency_ms=(time.perf_counter() - t0) * 1000, retries=n429, http_429=n429)
        except FetchError as exc:
            content = self._fallback_bytes(url, params, str(exc))
            self._log_request(
                url, mode="fallback_fixture", status=None, nbytes=len(content),
                latency_ms=(time.perf_counter() - t0) * 1000, error=str(exc),
            )
        self.cache.write_bytes(url, content, filename)
        return content

    def get_text(
        self,
        url: str,
        params: dict | None = None,
        retries: int = MAX_ATTEMPTS,
        timeout: int | tuple | None = None,
        backoff: float = DEFAULT_BACKOFF_S,
        filename: str | None = None,
    ) -> str:
        return self.get_bytes(url, params, retries, timeout, backoff, filename).decode("utf-8", errors="replace")

    def post_json(
        self,
        url: str,
        payload: dict | None = None,
        retries: int = MAX_ATTEMPTS,
        timeout: int | tuple | None = None,
        backoff: float = DEFAULT_BACKOFF_S,
    ) -> Any:
        cache_key = "POST " + FixtureStore.key(url, payload)
        cached = self.cache.read_json(cache_key, None)
        if cached is not None:
            data = self.cache.unwrap_json(cached)
            self._log_request(url, mode="cache", status=None, nbytes=len(json.dumps(data, default=str)), latency_ms=0)
            return data
        if self.fixtures is not None:
            data = json.loads(self.fixtures.lookup_post_bytes(url, payload).decode())
            self.cache.write_json(cache_key, None, data, resolved_url=cache_key)
            self._count_call()
            self._log_request(url, mode="fixture", status=None, nbytes=len(json.dumps(data, default=str)), latency_ms=0)
            return data
        t0 = time.perf_counter()
        try:
            data = self._request_post_json(
                url, payload or {}, bound_attempts(retries), bound_timeout(timeout), bound_backoff(backoff)
            )
            n429 = self._take_429()
            self._log_request(url, mode="live", status=200, nbytes=len(json.dumps(data, default=str)), latency_ms=(time.perf_counter() - t0) * 1000, retries=n429, http_429=n429)
        except FetchError as exc:
            data = self._fallback_post_json(url, payload, str(exc))
            self._log_request(
                url, mode="fallback_fixture", status=None, nbytes=len(json.dumps(data, default=str)),
                latency_ms=(time.perf_counter() - t0) * 1000, error=str(exc),
            )
        self.cache.write_json(cache_key, None, data, resolved_url=url)
        return data

    def _count_call(self) -> None:
        with self._lock:
            self.calls += 1

    def _host(self, url: str) -> str:
        return urlparse(url).netloc or url

    def _circuit_open(self, url: str) -> bool:
        with self._lock:
            return self._host(url) in self._open_hosts

    def _note_429(self, url: str) -> None:
        with self._lock:
            self._pending_429 = getattr(self, "_pending_429", 0) + 1

    def _take_429(self) -> int:
        with self._lock:
            n = getattr(self, "_pending_429", 0)
            self._pending_429 = 0
            return n

    def _note_host_success(self, url: str) -> None:
        host = self._host(url)
        with self._lock:
            self._host_failures[host] = 0

    def _note_host_failure(self, url: str) -> None:
        host = self._host(url)
        with self._lock:
            n = self._host_failures.get(host, 0) + 1
            self._host_failures[host] = n
            if n >= HOST_FAILURE_THRESHOLD:
                self._open_hosts.add(host)

    def _record_fallback(self, url: str, reason: str, kind: str) -> None:
        event = {
            "url": url,
            "host": self._host(url),
            "reason": reason,
            "fallback": kind,
            "live_ok": False,
            "stale": True,
        }
        with self._lock:
            self.fallback_events.append(event)

    def _fallback_json(self, url: str, params: dict | None, reason: str) -> Any:
        store = self.fallback_fixtures
        if store is None or not store.has(url, params):
            raise FetchError(reason)
        data = store.lookup_json(url, params)
        self._record_fallback(url, reason, "fixture")
        return data

    def _fallback_bytes(self, url: str, params: dict | None, reason: str) -> bytes:
        store = self.fallback_fixtures
        if store is None or not store.has(url, params):
            raise FetchError(reason)
        content = store.lookup_bytes(url, params)
        self._record_fallback(url, reason, "fixture")
        return content

    def _fallback_post_json(self, url: str, payload: dict | None, reason: str) -> Any:
        store = self.fallback_fixtures
        if store is None or not store.has_post(url, payload):
            raise FetchError(reason)
        data = json.loads(store.lookup_post_bytes(url, payload).decode())
        self._record_fallback(url, reason, "fixture")
        return data

    def _retry_after(self, response: requests.Response, backoff: float) -> float:
        header = response.headers.get("Retry-After")
        if header:
            try:
                return min(max(float(header), 0.5), timeout_budget()[2])
            except ValueError:
                pass
        return min(backoff, DEFAULT_BACKOFF_S)

    def _maybe_sleep(self, attempt: int, attempts: int, delay: float) -> None:
        if attempt < attempts - 1:
            self.sleeper(delay)

    def _request_json(self, url, params, attempts, timeout, backoff):
        if self._circuit_open(url):
            raise FetchError(f"Live fetch skipped; host circuit open for {self._host(url)}: {url}")
        last = None
        for attempt in range(attempts):
            self._count_call()
            try:
                r = self.session.get(url, params=params, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code == 429:
                        self._note_429(url)
                    self._maybe_sleep(attempt, attempts, self._retry_after(r, backoff))
                    continue
                if r.status_code != 200:
                    self._note_host_failure(url)
                    with self._lock:
                        self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}: {r.text[:200]}")
                self._note_host_success(url)
                return r.json(), r.url
            except requests.exceptions.SSLError as e:
                last = repr(e)
                try:
                    r = self.session.get(url, params=params, timeout=timeout, verify=False)
                    if r.status_code == 200:
                        self._note_host_success(url)
                        return r.json(), r.url
                except (requests.Timeout, requests.ConnectionError, ValueError) as inner:
                    last = repr(inner)
                self._maybe_sleep(attempt, attempts, backoff)
            except (requests.Timeout, requests.ConnectionError, ValueError) as e:
                last = repr(e)
                self._maybe_sleep(attempt, attempts, backoff)
        self._note_host_failure(url)
        with self._lock:
            self.failures += 1
        raise FetchError(f"Failed after {attempts} tries: {url} ({last})")

    def _request_bytes(self, url, params, attempts, timeout, backoff) -> bytes:
        if self._circuit_open(url):
            raise FetchError(f"Live fetch skipped; host circuit open for {self._host(url)}: {url}")
        last = None
        for attempt in range(attempts):
            self._count_call()
            try:
                r = self.session.get(url, params=params, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code == 429:
                        self._note_429(url)
                    self._maybe_sleep(attempt, attempts, self._retry_after(r, backoff))
                    continue
                if r.status_code != 200:
                    self._note_host_failure(url)
                    with self._lock:
                        self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}")
                self._note_host_success(url)
                return r.content
            except requests.exceptions.SSLError as e:
                last = repr(e)
                try:
                    r = self.session.get(url, params=params, timeout=timeout, verify=False)
                    if r.status_code == 200:
                        self._note_host_success(url)
                        return r.content
                except (requests.Timeout, requests.ConnectionError) as inner:
                    last = repr(inner)
                self._maybe_sleep(attempt, attempts, backoff)
            except (requests.Timeout, requests.ConnectionError) as e:
                last = repr(e)
                self._maybe_sleep(attempt, attempts, backoff)
        self._note_host_failure(url)
        with self._lock:
            self.failures += 1
        raise FetchError(f"Failed after {attempts} tries: {url} ({last})")

    def _request_post_json(self, url, payload, attempts, timeout, backoff):
        if self._circuit_open(url):
            raise FetchError(f"Live fetch skipped; host circuit open for {self._host(url)}: {url}")
        last = None
        for attempt in range(attempts):
            self._count_call()
            try:
                r = self.session.post(url, json=payload, timeout=timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}: {r.text[:200]}"
                    if r.status_code == 429:
                        self._note_429(url)
                    self._maybe_sleep(attempt, attempts, self._retry_after(r, backoff))
                    continue
                if r.status_code != 200:
                    self._note_host_failure(url)
                    with self._lock:
                        self.failures += 1
                    raise FetchError(f"HTTP {r.status_code} for {r.url}: {r.text[:200]}")
                self._note_host_success(url)
                return r.json()
            except (requests.Timeout, requests.ConnectionError, ValueError) as e:
                last = repr(e)
                self._maybe_sleep(attempt, attempts, backoff)
        self._note_host_failure(url)
        with self._lock:
            self.failures += 1
        raise FetchError(f"Failed after {attempts} tries: POST {url} ({last})")
