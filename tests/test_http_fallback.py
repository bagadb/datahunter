import json
from pathlib import Path

import requests

from engine.ingestion.fallback import annotate_freshness, source_for_url
from engine.ingestion.freshness import FreshnessTracker
from engine.ingestion.http import FetchError, FixtureStore, HttpClient


class TimeoutSession:
    def __init__(self):
        self.headers = {}
        self.calls = 0
        self.timeouts = []

    def get(self, url, params=None, timeout=None, verify=True):
        self.calls += 1
        self.timeouts.append(timeout)
        raise requests.Timeout("simulated slow government feed")

    def post(self, url, json=None, timeout=None):
        return self.get(url, timeout=timeout)


def _fixture_dir(tmp_path: Path) -> Path:
    root = tmp_path / "fixtures"
    root.mkdir()
    (root / "payload.json").write_text(json.dumps({"source": "fixture", "value": 7}))
    (root / "index.json").write_text(json.dumps({
        "https://api.agmarknet.gov.in/v1/daily-price-arrival/filters": "payload.json",
    }))
    return root


def test_live_timeout_falls_back_to_fixture_and_records_event(tmp_path):
    store = FixtureStore(_fixture_dir(tmp_path))
    session = TimeoutSession()
    client = HttpClient(session=session, sleeper=lambda s: None, fallback_fixtures=store)
    data = client.get_json("https://api.agmarknet.gov.in/v1/daily-price-arrival/filters")
    assert data == {"source": "fixture", "value": 7}
    assert session.calls == 2
    summary = client.ingestion_summary()
    assert summary["live_failures"] == 1
    event = summary["fallbacks"][0]
    assert event["live_ok"] is False
    assert event["stale"] is True
    assert event["fallback"] == "fixture"
    assert "Timeout" in event["reason"] or "Failed after" in event["reason"]


def test_missing_fixture_does_not_fabricate(tmp_path):
    store = FixtureStore(_fixture_dir(tmp_path))
    client = HttpClient(session=TimeoutSession(), sleeper=lambda s: None, fallback_fixtures=store)
    try:
        client.get_json("https://api.agmarknet.gov.in/v1/unknown")
        assert False, "expected FetchError"
    except FetchError as exc:
        assert "Failed after 2 tries" in str(exc)
    assert client.ingestion_summary()["live_failures"] == 0


def test_circuit_breaker_skips_later_live_calls(tmp_path):
    store = FixtureStore(_fixture_dir(tmp_path))
    session = TimeoutSession()
    client = HttpClient(session=session, sleeper=lambda s: None, fallback_fixtures=store)
    url = "https://api.agmarknet.gov.in/v1/daily-price-arrival/filters"
    client.get_json(url, use_cache=False)
    client.get_json(url, use_cache=False)
    calls_after_two_failures = session.calls
    client.get_json(url, use_cache=False)
    assert session.calls == calls_after_two_failures
    assert "api.agmarknet.gov.in" in client.ingestion_summary()["circuit_open_hosts"]


def test_annotate_freshness_marks_fallback_stale(tmp_path):
    store = FixtureStore(_fixture_dir(tmp_path))
    client = HttpClient(session=TimeoutSession(), sleeper=lambda s: None, fallback_fixtures=store)
    client.get_json("https://api.agmarknet.gov.in/v1/daily-price-arrival/filters")
    tracker = FreshnessTracker()
    tracker.record("agmarknet", endpoint="https://api.agmarknet.gov.in", last_updated="2026-12", ok=True)
    annotate_freshness(tracker, client)
    row = tracker.as_dict()["agmarknet"]
    assert row["ok"] is True
    assert row["live_ok"] is False
    assert row["fallback"] == "fixture"
    assert row["stale"] is True
    assert row["fetch_status"] == "fallback_fixture"
    assert source_for_url("https://api.agmarknet.gov.in/v1/x") == "agmarknet"
