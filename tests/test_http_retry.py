from engine.ingestion.http import FetchError, HttpClient


class FakeResp:
    def __init__(self, status, payload=None, text="", headers=None, url="http://example.test"):
        self.status_code = status
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}
        self.url = url

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        return self.responses.pop(0)


def test_retries_429_then_succeeds():
    session = FakeSession([
        FakeResp(429, text="slow down", headers={"Retry-After": "0"}),
        FakeResp(200, payload={"ok": True}),
    ])
    sleeps = []
    client = HttpClient(session=session, sleeper=lambda s: sleeps.append(s))
    data = client.get_json("http://example.test/x", retries=3, backoff=0.01)
    assert data == {"ok": True}
    assert session.calls == 2
    assert sleeps


def test_gives_up_after_retries():
    session = FakeSession([FakeResp(503, text="nope") for _ in range(3)])
    client = HttpClient(session=session, sleeper=lambda s: None)
    try:
        client.get_json("http://example.test/x", retries=3, backoff=0.01)
        assert False, "expected FetchError"
    except FetchError as exc:
        assert "Failed after 3 tries" in str(exc)
