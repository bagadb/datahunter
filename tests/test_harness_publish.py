import json

import pytest

from harness.db import HarnessDB
from harness.publisher import PublishError, approve_run, gate_publish, publish_run, reject_run


def _ok_run(db, tmp_path):
    run_id = db.insert_run("food_intelligence", "2026-12-21", "manual", status="ok")
    summary = {
        "generation_status": "ok",
        "validation": {"ok": True, "n_checks": 4, "n_failed": 0, "checks": []},
        "approval_status": "pending_review",
    }
    db.update_run(run_id, status="ok", summary_json=json.dumps(summary), approval_status="pending_review")
    out = tmp_path / "output" / "food_intelligence" / "2026-12-21"
    latest = tmp_path / "output" / "food_intelligence" / "latest"
    out.mkdir(parents=True)
    latest.mkdir(parents=True)
    (out / "run_summary.json").write_text(json.dumps(summary))
    (latest / "run_summary.json").write_text(json.dumps({**summary, "run_date": "2026-12-21"}))
    (out / "report.html").write_text("<html>preview</html>")
    return run_id


def test_publish_blocked_until_validation_and_approval(tmp_path):
    db = HarnessDB(tmp_path / "harness.sqlite")
    run_id = db.insert_run("food_intelligence", "2026-12-21", "manual")
    db.update_run(
        run_id,
        status="validation_failed",
        summary_json=json.dumps({"generation_status": "validation_failed", "validation": {"n_failed": 2, "checks": [{"name": "pdf", "ok": False}]}}),
    )
    gate = gate_publish(db.get_run(run_id))
    assert gate["ok"] is False
    assert "validation_failed" in gate["reason"]
    with pytest.raises(PublishError):
        approve_run(db, run_id)
    db.close()


def test_approve_then_dry_run_publish(tmp_path, monkeypatch):
    db = HarnessDB(tmp_path / "harness.sqlite")
    run_id = _ok_run(db, tmp_path)
    pending = gate_publish(db.get_run(run_id))
    assert pending["ok"] is False
    assert "approved" in pending["reason"]
    approve_run(db, run_id)
    ready = gate_publish(db.get_run(run_id))
    assert ready["ok"] is True

    def fake_portal(workdir, output, cname=None):
        output.mkdir(parents=True, exist_ok=True)
        index = output / "index.html"
        index.write_text("portal")
        return index

    monkeypatch.setattr("harness.publisher.build_portal", fake_portal)
    result = publish_run(db, run_id, workdir=tmp_path, dry_run=True)
    assert result["ok"] is True
    assert result["url"] == "https://datahunter.shreyasl.work"
    assert result["dry_run"] is True
    db.close()


def test_reject_records_reason_and_blocks_publish(tmp_path):
    db = HarnessDB(tmp_path / "harness.sqlite")
    run_id = _ok_run(db, tmp_path)
    reject_run(db, run_id, "Headline overclaims the mandi move.")
    run = db.get_run(run_id)
    assert run["approval_status"] == "rejected"
    assert "overclaims" in run["reject_reason"]
    gate = gate_publish(run)
    assert gate["ok"] is False
    db.close()
