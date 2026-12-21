import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(product: str, fixtures: Path, work: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable, "-m", "engine.run",
            "--product", product,
            "--mode", "both",
            "--date", "2026-12-21",
            "--offline-fixtures", str(fixtures),
            "--workdir", str(work),
        ],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


def test_portal_builds_index_and_wrapped_briefs(tmp_path):
    _run("food_intelligence", ROOT / "tests" / "fixtures" / "food_intelligence", tmp_path)
    _run("trade_intelligence", ROOT / "tests" / "fixtures" / "trade_intelligence", tmp_path)
    site = tmp_path / "site"
    proc = subprocess.run(
        [sys.executable, "-m", "engine.portal", "--output", str(site), "--workdir", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    index = (site / "index.html").read_text()
    assert "India Food-Inflation Early-Warning" in index or "Food-Inflation" in index
    assert "India Port &amp; Trade Pulse" in index
    assert "Open Interactive Brief" in index
    assert "catchy" in index
    food_summary = __import__("json").loads((tmp_path / "output" / "food_intelligence" / "2026-12-21" / "run_summary.json").read_text())
    trade_summary = __import__("json").loads((tmp_path / "output" / "trade_intelligence" / "2026-12-21" / "run_summary.json").read_text())
    assert food_summary["catchy_headline"]
    assert food_summary["layman_summary"]
    assert food_summary["approval_status"] == "pending_review"
    assert food_summary["catchy_headline"] in index
    assert trade_summary["catchy_headline"] in index
    food_brief = (site / "r" / "food_intelligence" / "2026-12-21" / "report.html").read_text()
    assert "What this actually means" in food_brief
    assert food_summary["catchy_headline"] in food_brief
    assert "What this actually means" in food_brief
    assert "Kitchen prices are likely" in food_brief
    assert "tabular-nums" in index
    brief = site / "r" / "trade_intelligence" / "2026-12-21" / "report.html"
    page = brief.read_text()
    assert "Portal home" in page
    assert "What this actually means" in page
    assert trade_summary["catchy_headline"] in page
    assert "Port delays are likely" in page
    assert "csv_pack.zip" in page
    assert (site / "r" / "trade_intelligence" / "2026-12-21" / "csv_pack.zip").exists()
    assert (site / "CNAME").read_text().strip() == "datahunter.shreyasl.work"
    assert (site / ".nojekyll").exists()
    assert "Evidence &amp; raw data" in index
    assert "/bts" in page
