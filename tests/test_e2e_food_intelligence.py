import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "food_intelligence"


@pytest.fixture(scope="module")
def e2e_run(tmp_path_factory):
    work = tmp_path_factory.mktemp("e2e")
    cmd = [
        sys.executable, "-m", "engine.run",
        "--product", "food_intelligence",
        "--mode", "both",
        "--date", "2026-12-21",
        "--offline-fixtures", str(FIXTURES),
        "--workdir", str(work),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return work, proc


def test_e2e_outputs_and_checks(e2e_run):
    work, proc = e2e_run
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "Commentary source:" in (proc.stdout + proc.stderr)
    out = work / "output" / "food_intelligence" / "2026-12-21"
    for name in (
        "pressure_scores.csv", "mandi_national.csv", "mandi_states.csv", "cpi_items.csv",
        "early_warning.png", "score_drivers.png", "run_summary.json", "summary.md",
        "report.html", "food_inflation_report.pdf", "signals_and_backtest.json", "forward_calls.csv",
    ):
        assert (out / name).exists(), name
    df = pd.read_csv(out / "pressure_scores.csv")
    assert len(df) == 21
    assert set(df.signal) <= {"WARNING", "WATCH", "EASING", "INSUFFICIENT DATA"}
    summary = json.loads((out / "run_summary.json").read_text())
    assert summary["generation_status"] == "ok"
    assert summary["validation"]["n_failed"] == 0
    html = (out / "report.html").read_text()
    assert "tabular-nums" in html
    assert "Freshness" in html
    assert "What's likely to happen next" in html
    assert "Past track record" in html or "would it have been right" in html
    assert summary["catchy_headline"]
    assert summary["layman_summary"]
    assert summary["approval_status"] == "pending_review"
    assert summary["catchy_headline"] in html
    backtest = json.loads((out / "signals_and_backtest.json").read_text())
    assert backtest.get("today", {}).get("calls")
    assert (backtest.get("overall") or {}).get("next_release", {}).get("calls", 0) > 0
    md = (out / "summary.md").read_text()
    assert "India Food-Inflation" in md
    pdf = out / "food_inflation_report.pdf"
    assert pdf.stat().st_size > 1000
    # idempotent re-run
    proc2 = subprocess.run(
        [sys.executable, "-m", "engine.run", "--product", "food_intelligence", "--mode", "both",
         "--date", "2026-12-21", "--offline-fixtures", str(FIXTURES), "--workdir", str(work)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    import sqlite3
    conn = sqlite3.connect(work / "data" / "report_factory.sqlite")
    n_obs = conn.execute("select count(*) from observations where product='food_intelligence' and obs_date='2026-12-21'").fetchone()[0]
    n_runs = conn.execute("select count(*) from runs where product='food_intelligence' and run_date='2026-12-21'").fetchone()[0]
    conn.close()
    assert n_obs > 0
    assert n_runs == 2  # client + personal
