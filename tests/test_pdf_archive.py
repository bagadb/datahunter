from pathlib import Path

from engine.ingestion.pdf import archive_pdf, extract_text, is_pdf


def test_archive_keeps_both_versions_when_bytes_change(tmp_path: Path):
    first = b"%PDF-1.4 first"
    second = b"%PDF-1.4 second"
    a = archive_pdf(first, tmp_path, "daily.pdf")
    b = archive_pdf(second, tmp_path, "daily.pdf")
    assert a.name == "daily.pdf"
    assert b.name != "daily.pdf"
    assert a.read_bytes() == first
    assert b.read_bytes() == second
    assert is_pdf(first)
    assert not is_pdf(b"not a pdf")


def test_extract_text_reads_fixture_pdf():
    pdf = Path(__file__).resolve().parent / "fixtures" / "trade_intelligence" / "chennai_cargo.pdf"
    text = extract_text(pdf)
    assert "18420" in text
    assert "TONNES" in text
