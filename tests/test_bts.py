import json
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


def test_bts_evidence_ledger_and_cname(tmp_path):
    _run("food_intelligence", ROOT / "tests" / "fixtures" / "food_intelligence", tmp_path)
    _run("trade_intelligence", ROOT / "tests" / "fixtures" / "trade_intelligence", tmp_path)
    site = tmp_path / "site"
    proc = subprocess.run(
        [sys.executable, "-m", "engine.portal", "--output", str(site), "--workdir", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (site / "CNAME").read_text().strip() == "datahunter.shreyasl.work"
    page = (site / "bts" / "index.html").read_text()
    assert "Behind the scenes" in page
    assert "tabular-nums" in page
    assert "Programmatic validation ledger" in page
    catalog = json.loads((site / "bts" / "evidence.json").read_text())
    products = {p["id"]: p for p in catalog["products"]}
    assert "food_intelligence" in products and "trade_intelligence" in products
    food = products["food_intelligence"]["runs"][0]
    trade = products["trade_intelligence"]["runs"][0]
    assert food["provenance"]["started_at_ist"].endswith("IST")
    assert food["provenance"]["verdict"] == "PASS"
    assert food["provenance"]["approval_status"] == "pending_review"
    assert food["provenance"]["catchy_headline"]
    assert food["provenance"]["layman_summary"]
    assert "pending_review" in page or "Approval status" in page
    assert "Human review" in page
    assert len(food["checks"]) >= 57
    assert trade["sources"]
    paradip = next(s for s in trade["sources"] if s["source"] == "paradip")
    assert paradip["registry"] == "DH-0874"
    assert paradip["sha256"] != "n/a"
    assert paradip["href"]
    assert (site / "bts" / paradip["href"]).exists()
    assert any(f["name"].endswith(".pdf.txt") or f.get("text_href") for f in trade["raw_files"])
    assert (site / "bts" / "processed" / "trade_intelligence" / "2026-12-21" / "port_pulse.csv").exists()
    readme = (ROOT / "README.md").read_text()
    assert "Host: datahunter" in readme
    assert "bagadb.github.io" in readme
    assert "bagadb/datahunter" in readme
    workflow = (ROOT / ".github" / "workflows" / "portal.yml").read_text()
    daily = (ROOT / ".github" / "workflows" / "daily_reports.yml").read_text()
    assert "bagadb/datahunter" in workflow
    assert "datahunter.shreyasl.work" in workflow
    assert "reports.shreyasl.work" not in readme
    assert "GitHub Actions" in workflow
    assert "OCI" not in workflow
    assert "OCI" not in daily
    assert 'cron: "30 1 * * *"' not in daily
    assert "workflow_dispatch" in daily
