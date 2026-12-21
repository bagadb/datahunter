from pathlib import Path

from engine.ingestion.pdf import extract_text
from products.trade_intelligence.parsers import parse_jnpa, parse_mangalore, parse_paradip

FIX = Path(__file__).resolve().parent / "fixtures" / "trade_intelligence"


def test_paradip_latest_fixture():
    parsed = parse_paradip(extract_text(FIX / "paradip" / "dtr2112.pdf"))
    assert parsed["obs_date"] == "2026-12-20"
    assert parsed["cargo_t"] == 365749
    assert parsed["anchorage"] == 13
    assert parsed["berthed"] == 7


def test_jnpa_fixture_leaves_anchorage_missing():
    parsed = parse_jnpa(extract_text(FIX / "jnpa.pdf"))
    assert parsed["obs_date"] == "2026-12-21"
    assert parsed["cargo_t"] == 305455.86
    assert parsed["teu"] == 25455
    assert parsed["anchorage"] is None


def test_mangalore_latest_fixture():
    parsed = parse_mangalore(extract_text(FIX / "mangalore" / "21-12-2026_0.pdf"))
    assert parsed["obs_date"] == "2026-12-21"
    assert parsed["cargo_t"] == 106603
    assert parsed["berthed"] == 14
    assert parsed["anchorage"] == 6
