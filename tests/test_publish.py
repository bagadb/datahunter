from pathlib import Path

from engine.approval import pending_fields
from engine.publish import build_pr_body, stamp_approval


def test_pr_body_includes_headline_layman_and_validation(tmp_path):
    for product, headline, layman in (
        ("food_intelligence", "Rice leads 7 foods on a caution watch", "Kitchen prices are likely to stay sticky."),
        ("trade_intelligence", "Paradip is jammed and the pulse sits at 42.3", "Port delays are likely to linger."),
    ):
        out = tmp_path / "output" / product / "2026-12-21"
        out.mkdir(parents=True)
        (out / "run_summary.json").write_text(
            """{
              "catchy_headline": "%s",
              "layman_summary": "%s",
              "generation_status": "ok",
              "commentary_source": "fallback",
              "approval_status": "pending_review",
              "validation": {"n_checks": 10, "n_failed": 0},
              "freshness": {"agmarknet": {"ok": true, "last_updated": "2026-12"}}
            }""" % (headline, layman)
        )
    body = build_pr_body(tmp_path, "2026-12-21")
    assert "Rice leads 7 foods on a caution watch" in body
    assert "Paradip is jammed and the pulse sits at 42.3" in body
    assert "Kitchen prices are likely to stay sticky." in body
    assert "pending_review" in body
    assert "10 checks, 0 failed" in body
    assert "datahunter.shreyasl.work" in body


def test_stamp_pending_and_approved(tmp_path):
    latest = tmp_path / "output" / "food_intelligence" / "latest"
    dated = tmp_path / "output" / "food_intelligence" / "2026-12-21"
    latest.mkdir(parents=True)
    dated.mkdir(parents=True)
    (latest / "run_summary.json").write_text('{"run_date": "2026-12-21"}')
    (dated / "run_summary.json").write_text('{"run_date": "2026-12-21"}')
    stamp_approval(tmp_path, "2026-12-21", pending_fields())
    text = (dated / "run_summary.json").read_text()
    assert "pending_review" in text
    stamp_approval(tmp_path, "2026-12-21", {
        "approval_status": "approved",
        "approved_by": "master-merge",
        "reviewed_at": "2026-12-21T00:00:00+00:00",
    })
    approved = (latest / "run_summary.json").read_text()
    assert "approved" in approved
    assert "master-merge" in approved
    assert Path(tmp_path / "output" / "food_intelligence" / "latest" / "run_summary.json").exists()
