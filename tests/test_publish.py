from pathlib import Path

from engine.approval import pending_fields
from engine.publish import (
    _output_paths,
    build_pr_body,
    freshness_summary,
    kolkata_today,
    open_review_pr,
    stamp_approval,
)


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
              "freshness": {"agmarknet": {"ok": true, "last_updated": "2026-12", "fallback": "fixture", "fetch_status": "fallback_fixture"}},
              "ingestion": {"fallbacks": [{"url": "https://api.agmarknet.gov.in/x", "fallback": "fixture"}]}
            }""" % (headline, layman)
        )
    body = build_pr_body(tmp_path, "2026-12-21")
    assert "Rice leads 7 foods on a caution watch" in body
    assert "Paradip is jammed and the pulse sits at 42.3" in body
    assert "Kitchen prices are likely to stay sticky." in body
    assert "pending_review" in body
    assert "10 checks, 0 failed" in body
    assert "datahunter.shreyasl.work" in body
    assert "fallback/stale" in body
    assert "failed live fetch is never recorded as a successful live pull" in body
    assert "merge this pull request into `master`" in body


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


def test_freshness_summary_marks_fallback():
    text = freshness_summary({
        "freshness": {
            "paradip": {
                "ok": True,
                "last_updated": "2026-12-20",
                "fallback": "fixture",
                "fetch_status": "fallback_fixture",
            }
        }
    })
    assert "fallback/stale" in text
    assert "paradip" in text


def test_publish_commits_dated_and_latest_outputs():
    paths = _output_paths("2026-12-21")
    assert "output/food_intelligence/2026-12-21" in paths
    assert "output/food_intelligence/latest" in paths
    assert "output/trade_intelligence/2026-12-21" in paths
    assert "output/trade_intelligence/latest" in paths
    assert kolkata_today()


def test_daily_workflow_is_primary_runner():
    root = Path(__file__).resolve().parent.parent
    daily = (root / ".github" / "workflows" / "daily_reports.yml").read_text()
    portal = (root / ".github" / "workflows" / "portal.yml").read_text()
    readme = (root / "README.md").read_text()
    assert 'cron: "30 1 * * *"' in daily
    assert "timeout-minutes: 15" in daily
    assert "contents: write" in daily
    assert "pull-requests: write" in daily
    assert "workflow_dispatch" in daily
    assert "run_date" in daily
    assert "offline" in daily
    assert "DATAHUNTER_LLM_BASE_URL" in daily
    assert "engine.publish" in daily
    assert "concurrency:" in daily
    assert "OCI" not in daily
    assert "OCI" not in portal
    assert "stamp-approved" in portal
    assert "GitHub Actions is the primary free" in readme
    assert "DATAHUNTER_LLM_MODEL" in readme
    assert "Settings → Secrets and variables → Actions" in readme


def test_open_review_pr_creates_then_updates(monkeypatch, tmp_path):
    calls = []

    class Result:
        def __init__(self, returncode=0, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd, cwd, check=True):
        calls.append(cmd)
        if cmd[:3] == ["gh", "pr", "list"]:
            if any(c[:3] == ["gh", "pr", "create"] for c in calls[:-1]):
                return Result(stdout='[{"number": 17}]')
            return Result(stdout="[]")
        if cmd[:3] == ["gh", "pr", "create"]:
            return Result(stdout="https://github.com/bagadb/datahunter/pull/17\n")
        if cmd[:3] == ["gh", "pr", "edit"]:
            return Result(stdout="")
        if cmd[:3] == ["gh", "pr", "view"]:
            return Result(stdout="https://github.com/bagadb/datahunter/pull/17\n")
        if cmd[:2] == ["git", "status"]:
            return Result(stdout="A  output/food_intelligence/latest/run_summary.json\n")
        if cmd[:2] == ["git", "config"] and len(cmd) == 3:
            return Result(stdout="github-actions[bot]\n")
        return Result(stdout="")

    monkeypatch.setattr("engine.publish._run", fake_run)
    for product in ("food_intelligence", "trade_intelligence"):
        out = tmp_path / "output" / product / "2026-12-21"
        out.mkdir(parents=True)
        (out / "run_summary.json").write_text(
            '{"catchy_headline": "Rice leads 7 foods on a caution watch",'
            '"layman_summary": "Kitchen prices are likely to stay sticky.",'
            '"approval_status": "pending_review","generation_status": "ok",'
            '"validation": {"n_checks": 3, "n_failed": 0},'
            '"freshness": {}, "commentary_source": "fallback"}'
        )
    created = open_review_pr(tmp_path, "2026-12-21")
    assert "pull/17" in created
    assert any(cmd[:3] == ["gh", "pr", "create"] for cmd in calls)
    updated = open_review_pr(tmp_path, "2026-12-21")
    assert "pull/17" in updated
    assert any(cmd[:3] == ["gh", "pr", "edit"] for cmd in calls)
    added = [cmd for cmd in calls if cmd[:2] == ["git", "add"]]
    assert added
    assert "output/food_intelligence/2026-12-21" in added[0]
    assert "output/trade_intelligence/latest" in added[0]
