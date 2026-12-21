from engine.ingestion.http import (
    CONNECT_TIMEOUT_S,
    DEFAULT_TIMEOUT,
    MAX_ATTEMPTS,
    READ_TIMEOUT_S,
    FetchError,
    HttpClient,
    bound_attempts,
    bound_timeout,
)


class FakeResp:
    def __init__(self, status, payload=None, text="", headers=None, url="http://example.test"):
        self.status_code = status
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}
        self.url = url
        self.content = text.encode() if text else b"{}"

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = 0
        self.timeouts = []

    def get(self, url, params=None, timeout=None, verify=True):
        self.calls += 1
        self.timeouts.append(timeout)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url, json=None, timeout=None):
        return self.get(url, timeout=timeout)


def test_retries_429_then_succeeds():
    session = FakeSession([
        FakeResp(429, text="slow down", headers={"Retry-After": "30"}),
        FakeResp(200, payload={"ok": True}),
    ])
    sleeps = []
    client = HttpClient(session=session, sleeper=lambda s: sleeps.append(s))
    data = client.get_json("http://example.test/x")
    assert data == {"ok": True}
    assert session.calls == 2
    assert sleeps
    assert max(sleeps) <= 2.0
    assert session.timeouts[0] == DEFAULT_TIMEOUT


def test_gives_up_after_one_retry():
    session = FakeSession([FakeResp(503, text="nope") for _ in range(4)])
    client = HttpClient(session=session, sleeper=lambda s: None)
    try:
        client.get_json("http://example.test/x", retries=6, backoff=8.0)
        assert False, "expected FetchError"
    except FetchError as exc:
        assert "Failed after 2 tries" in str(exc)
    assert session.calls == 2


def test_timeouts_are_clamped():
    assert bound_timeout(None) == (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)
    assert bound_timeout(120) == (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)
    assert bound_timeout((30, 90)) == (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)
    assert bound_attempts(6) == MAX_ATTEMPTS
    session = FakeSession([FakeResp(200, payload={"ok": True})])
    client = HttpClient(session=session, sleeper=lambda s: None)
    client.get_json("http://example.test/x", timeout=90)
    assert session.timeouts == [DEFAULT_TIMEOUT]
