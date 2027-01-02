"""Approve, reject, and publish a validated report to GitHub Pages."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from engine.approval import APPROVED, approved_fields
from engine.paths import ROOT
from engine.portal.build import build_portal
from engine.product import list_products
from harness.clock import iso
from harness.db import HarnessDB

PAGES_URL = "https://datahunter.shreyasl.work"
CNAME = "datahunter.shreyasl.work"


class PublishError(RuntimeError):
    pass


def _summary(run: dict[str, Any]) -> dict[str, Any]:
    raw = run.get("summary_json")
    if not raw:
        return {}
    return json.loads(raw)


def gate_publish(run: dict[str, Any] | None) -> dict[str, Any]:
    if not run:
        return {"ok": False, "reason": "No run was found to publish."}
    if run.get("status") != "ok":
        return {
            "ok": False,
            "reason": f"Publish is blocked because the run status is {run.get('status')}. Validate a successful run first.",
        }
    summary = _summary(run)
    validation = summary.get("validation") or {}
    if summary.get("generation_status") not in (None, "ok") or int(validation.get("n_failed") or 0) > 0:
        failed = [c.get("name") for c in (validation.get("checks") or []) if not c.get("ok")]
        return {
            "ok": False,
            "reason": "Publish is blocked because validation failed: " + (", ".join(failed) or "see validation checks"),
        }
    if (run.get("approval_status") or "") != APPROVED:
        return {
            "ok": False,
            "reason": "Publish is blocked until this run is approved. Review the preview, then Approve.",
        }
    return {"ok": True, "reason": "Validation passed and the run is approved."}


def approve_run(db: HarnessDB, run_id: int, approved_by: str = "harness") -> dict[str, Any]:
    run = db.get_run(run_id)
    if not run:
        raise PublishError("Run not found.")
    if run.get("status") != "ok":
        raise PublishError("Only a successful, validated run can be approved.")
    stamp = iso()
    db.update_run(run_id, approval_status=APPROVED, approved_by=approved_by, reviewed_at=stamp, reject_reason=None)
    _stamp_output(run, approved_fields(approved_by, stamp))
    return db.get_run(run_id) or run


def reject_run(db: HarnessDB, run_id: int, reason: str) -> dict[str, Any]:
    run = db.get_run(run_id)
    if not run:
        raise PublishError("Run not found.")
    why = (reason or "").strip() or "Rejected in the harness without a written reason."
    db.update_run(
        run_id,
        approval_status="rejected",
        approved_by=None,
        reviewed_at=iso(),
        reject_reason=why,
    )
    return db.get_run(run_id) or run


def _stamp_output(run: dict[str, Any], fields: dict[str, Any], workdir: Path | None = None) -> None:
    root = Path(workdir) if workdir else ROOT
    product = run["product"]
    run_date = run["run_date"]
    for path in (
        root / "output" / product / run_date / "run_summary.json",
        root / "output" / product / "latest" / "run_summary.json",
    ):
        if not path.exists():
            continue
        payload = json.loads(path.read_text())
        payload.update(fields)
        path.write_text(json.dumps(payload, indent=2, default=str) + "\n")


def _git(workdir: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=workdir, text=True, capture_output=True, check=check)


def publish_run(
    db: HarnessDB,
    run_id: int,
    *,
    workdir: Path | None = None,
    dry_run: bool = False,
    remote: str = "origin",
    branch: str = "master",
) -> dict[str, Any]:
    run = db.get_run(run_id)
    gate = gate_publish(run)
    if not gate["ok"]:
        raise PublishError(gate["reason"])
    assert run is not None
    root = Path(workdir) if workdir else ROOT
    publish_id = db.insert_publish(run["product"], run_id, run["run_date"])
    try:
        _stamp_output(run, approved_fields(run.get("approved_by") or "harness", run.get("reviewed_at")), root)
        site = root / "site"
        index = build_portal(root, site, cname=CNAME)
        if not index.exists():
            raise PublishError("Portal build failed: site/index.html is missing.")
        url = PAGES_URL
        detail = f"Built portal for {run['product']} {run['run_date']}."
        if dry_run or os.environ.get("DATAHUNTER_PUBLISH_DRY_RUN") == "1":
            sha = None
            try:
                sha = (_git(root, ["rev-parse", "HEAD"], check=False).stdout or "").strip() or None
            except Exception:
                sha = None
            db.update_publish(
                publish_id,
                finished_at=iso(),
                status="ok",
                url=url,
                detail=detail + " Dry run: git push was skipped.",
                commit_sha=sha,
            )
            return {"ok": True, "url": url, "dry_run": True, "detail": detail, "publish_id": publish_id}

        _git(root, ["add", "-f", f"output/{run['product']}/{run['run_date']}", f"output/{run['product']}/latest"])
        # Keep the other product's latest output on the Pages build if it exists.
        for product in list_products():
            latest = root / "output" / product / "latest"
            if latest.exists():
                _git(root, ["add", "-f", f"output/{product}/latest"], check=False)
        status = _git(root, ["status", "--porcelain"], check=False)
        if status.stdout.strip():
            msg = f"Publish {run['product']} {run['run_date']} from Data Hunter Harness"
            committed = _git(root, ["commit", "-m", msg], check=False)
            if committed.returncode != 0 and "nothing to commit" not in (committed.stdout + committed.stderr):
                raise PublishError((committed.stderr or committed.stdout or "git commit failed").strip())
        pushed = _git(root, ["push", remote, f"HEAD:{branch}"], check=False)
        if pushed.returncode != 0:
            raise PublishError((pushed.stderr or pushed.stdout or "git push failed").strip())
        sha = (_git(root, ["rev-parse", "HEAD"], check=False).stdout or "").strip() or None
        db.update_publish(
            publish_id,
            finished_at=iso(),
            status="ok",
            url=url,
            detail=detail + " Pushed to " + branch,
            commit_sha=sha,
        )
        db.set("last_publish_at", iso())
        db.set("last_publish_url", url)
        return {"ok": True, "url": url, "dry_run": False, "detail": detail, "publish_id": publish_id}
    except Exception as exc:  # noqa: BLE001
        db.update_publish(publish_id, finished_at=iso(), status="error", url=PAGES_URL, detail=str(exc))
        if isinstance(exc, PublishError):
            raise
        raise PublishError(str(exc)) from exc
