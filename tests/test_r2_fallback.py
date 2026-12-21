from engine.storage.r2 import R2Sync, r2_configured


def test_r2_falls_back_when_env_unset(monkeypatch, tmp_path):
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    assert not r2_configured()
    sync = R2Sync()
    assert sync.enabled is False
    assert sync.restore_sqlite(tmp_path / "db.sqlite") is False
    assert sync.sync_run_artifacts("food_intelligence", "2026-12-21", tmp_path, tmp_path, tmp_path / "db.sqlite")["backend"] == "local"


def test_r2_mock_upload_download(tmp_path):
    class FakeClient:
        def __init__(self):
            self.store = {}

        def upload_file(self, local, bucket, key):
            self.store[key] = PathBytes(local)

        def download_file(self, bucket, key, local):
            if key not in self.store:
                raise FileNotFoundError(key)
            open(local, "wb").write(self.store[key])

    class PathBytes(bytes):
        def __new__(cls, path):
            return bytes.__new__(cls, open(path, "rb").read())

    src = tmp_path / "report_factory.sqlite"
    src.write_bytes(b"sqlite-bytes")
    client = FakeClient()
    sync = R2Sync(client=client, bucket="demo", prefix="rf")
    assert sync.upload_sqlite(src)
    dest = tmp_path / "restored.sqlite"
    assert sync.restore_sqlite(dest)
    assert dest.read_bytes() == b"sqlite-bytes"
