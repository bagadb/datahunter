"""Cloudflare R2 (S3-compatible) sync. Falls back to local storage when unset."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable


R2_ENV = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


def r2_configured(env: dict | None = None) -> bool:
    env = env or os.environ
    return all(env.get(k) for k in R2_ENV)


class R2Sync:
    def __init__(self, client=None, bucket: str | None = None, prefix: str = "report-factory"):
        self.bucket = bucket or os.environ.get("R2_BUCKET", "")
        self.prefix = prefix.strip("/")
        self.client = client
        self.enabled = bool(client) or r2_configured()
        if self.enabled and self.client is None:
            self.client = self._make_client()

    def _make_client(self):
        import boto3

        account = os.environ["R2_ACCOUNT_ID"]
        endpoint = os.environ.get("R2_ENDPOINT") or f"https://{account}.r2.cloudflarestorage.com"
        return boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
            region_name=os.environ.get("R2_REGION", "auto"),
        )

    def _key(self, remote: str) -> str:
        remote = remote.lstrip("/")
        return f"{self.prefix}/{remote}" if self.prefix else remote

    def download_file(self, remote: str, local: Path) -> bool:
        if not self.enabled:
            return False
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.client.download_file(self.bucket, self._key(remote), str(local))
            return True
        except Exception:
            return False

    def upload_file(self, local: Path, remote: str) -> bool:
        if not self.enabled:
            return False
        local = Path(local)
        if not local.exists():
            return False
        self.client.upload_file(str(local), self.bucket, self._key(remote))
        return True

    def upload_tree(self, local_dir: Path, remote_prefix: str) -> int:
        if not self.enabled:
            return 0
        local_dir = Path(local_dir)
        n = 0
        if not local_dir.exists():
            return 0
        for path in local_dir.rglob("*"):
            if path.is_file():
                rel = path.relative_to(local_dir).as_posix()
                self.upload_file(path, f"{remote_prefix.rstrip('/')}/{rel}")
                n += 1
        return n

    def restore_sqlite(self, local_db: Path) -> bool:
        return self.download_file("db/report_factory.sqlite", local_db)

    def upload_sqlite(self, local_db: Path) -> bool:
        return self.upload_file(local_db, "db/report_factory.sqlite")

    def sync_run_artifacts(self, product: str, run_date: str, output_dir: Path, snapshot_dir: Path, db_path: Path) -> dict:
        if not self.enabled:
            return {"enabled": False, "uploaded": 0, "backend": "local"}
        uploaded = 0
        uploaded += self.upload_tree(output_dir, f"outputs/{product}/{run_date}")
        uploaded += self.upload_tree(snapshot_dir, f"snapshots/{product}/{run_date}")
        if self.upload_sqlite(db_path):
            uploaded += 1
        return {"enabled": True, "uploaded": uploaded, "backend": "r2"}
