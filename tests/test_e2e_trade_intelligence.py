import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "trade_intelligence"


def test_trade_intelligence_offline_run(tmp_path):
    cmd = [
        sys.executable, "-m", "engine.run",
        "--product", "trade_intelligence",
        "--mode", "both",
        "--date", "2026-12-21",
        "--offline-fixtures", str(FIXTURES),
        "--workdir", str(tmp_path),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    out = tmp_path / "output" / "trade_intelligence" / "2026-12-21"
    for name in (
        "port_pulse.csv", "port_history.csv", "run_summary.json", "summary.md",
        "report.html", "trade_intelligence_report.pdf", "csv_pack/port_pulse.csv",
        "signals_and_backtest.json", "forward_calls.csv",
    ):
        assert (out / name).exists(), name
    table = pd.read_csv(out / "port_pulse.csv", keep_default_na=False)
    assert len(table) == 5
    assert set(table.status) <= {"CONGESTED", "ELEVATED", "NORMAL", "n/a"}
    jnpa = table[table.port_id == "jnpa"].iloc[0]
    assert jnpa.anchorage == "n/a"
    deen = table[table.port_id == "deendayal"].iloc[0]
    assert deen.cargo_t == "n/a"
    assert deen.status == "n/a"
    summary = json.loads((out / "run_summary.json").read_text())
    assert summary["generation_status"] == "ok"
    assert summary["validation"]["n_failed"] == 0
    assert summary["pulse_index"] is not None
    html = (out / "report.html").read_text()
    assert "tabular-nums" in html
    assert "n/a" in html
    assert "What's likely to happen next" in html
    assert summary["catchy_headline"]
    assert summary["layman_summary"]
    assert summary["approval_status"] == "pending_review"
    assert summary["catchy_headline"] in html
    backtest = json.loads((out / "signals_and_backtest.json").read_text())
    assert backtest.get("today", {}).get("calls")
    span = backtest.get("backtest_span") or {}
    assert span.get("first_date") and span.get("last_date")
    assert (backtest.get("data_notes") or {}).get("never_synthesized") is True
    archived = list((tmp_path / "data_cache" / "trade_intelligence" / "2026-12-21" / "pdfs").glob("*.pdf"))
    assert len(archived) >= 8
