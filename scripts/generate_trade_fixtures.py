"""Build offline fixtures for trade_intelligence from recorded public files.

Port PDFs are copied from a local download cache when present. Index pages and
the Chennai / Deendayal / Grid-India payloads are small recorded stand-ins that
match the live URL shapes. Coal and steel fixtures keep the official month
headers so the parsers can be tested without shipping the full monthly books.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "trade_intelligence"
CACHE = Path("/tmp/port-live")


def _pdf(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path))
    y = 800
    for line in lines:
        c.drawString(40, y, line)
        y -= 16
    c.save()


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    index: dict[str, str] = {}

    paradip_dir = OUT / "paradip"
    paradip_dir.mkdir()
    for day in range(15, 22):
        src = CACHE / "paradip" / f"dtr{day:02d}12.pdf"
        dest = paradip_dir / src.name
        shutil.copyfile(src, dest)
        url = f"https://www.paradipport.gov.in/uploads/2026/12/dtr{day:02d}12.pdf"
        index[url] = f"paradip/{src.name}"

    jnpa_html = OUT / "jnpa.html"
    jnpa_html.write_text(
        '<html><body><a href="https://www.jnport.gov.in/uploads/content_manager/'
        'Daily_Status_20261221121805.pdf">View</a></body></html>'
    )
    index["https://www.jnport.gov.in/page/daily-performance-report/L0RSb0dEcWVrQUxEM1VkaStJdG5xQT09"] = "jnpa.html"
    shutil.copyfile(CACHE / "jnpa.pdf", OUT / "jnpa.pdf")
    index["https://www.jnport.gov.in/uploads/content_manager/Daily_Status_20261221121805.pdf"] = "jnpa.pdf"

    nm_dir = OUT / "mangalore"
    nm_dir.mkdir()
    mapping = {
        "15-12-2026.pdf": "15-12-2026.pdf",
        "16-12-2026.pdf": "16-12-2026.pdf",
        "18-12-2026.pdf": "18-12-2026.pdf",
        "19-12-2026.pdf": "19-12-2026.pdf",
        "21-12-2026_0.pdf": "21-12-2026_0.pdf",
    }
    for name in mapping:
        shutil.copyfile(CACHE / "nm" / name, nm_dir / name)
        if name.endswith("_0.pdf"):
            url = "https://newmangaloreport.gov.in/sites/default/files/dailyvessel/21-12-2026_0.pdf"
        else:
            url = f"https://newmangaloreport.gov.in/sites/default/files/dailyvessel/{name}"
        index[url] = f"mangalore/{name}"

    chennai_index = {
        "data": [
            {"name": "cargohandled", "url": "https://www.chennaiport.gov.in/api/static/default/vessel_report/cargohandled.pdf"},
            {"name": "pos", "url": "https://www.chennaiport.gov.in/api/static/default/vessel_report/pos.pdf"},
        ]
    }
    (OUT / "chennai_index.json").write_text(json.dumps(chennai_index))
    index["https://api.chennaiport.gov.in/api/vessel-report-list"] = "chennai_index.json"
    _pdf(OUT / "chennai_cargo.pdf", [
        "CHENNAI PORT AUTHORITY",
        "CARGO HANDLED FROM 20.12.2026 TO 21.12.2026",
        "TOTAL CARGO HANDLED 18420 TONNES",
    ])
    _pdf(OUT / "chennai_pos.pdf", [
        "VESSEL POSITION ON 21/12/2026",
        "MV. EASTERN STAR",
        "MV. CORAL WIND",
        "MT. HARBOUR LIGHT",
        "MV. MONSOON",
        "MV. PALM COAST",
        "MT. BLUE ANCHOR",
        "MV. SOUTHERN CROSS",
        "MV. MARINA",
        "MV. BAY RUNNER",
        "MV. COASTAL PEARL",
        "MV. HARBOUR GATE",
        "MT. ENNORE",
    ])
    index["https://www.chennaiport.gov.in/api/static/default/vessel_report/cargohandled.pdf"] = "chennai_cargo.pdf"
    index["https://www.chennaiport.gov.in/api/static/default/vessel_report/pos.pdf"] = "chennai_pos.pdf"

    deendayal = {
        "data": {
            "attributes": {
                "updatedAt": "2026-12-21T06:10:00.000Z",
                "berthing_list": [
                    {"berthing_date": "2026-12-21"},
                    {"berthing_date": "2026-12-21"},
                    {"berthing_date": "2026-12-20"},
                    {"berthing_date": "2026-12-20"},
                    {"berthing_date": "2026-12-19"},
                ],
            }
        }
    }
    (OUT / "deendayal.json").write_text(json.dumps(deendayal))
    index["https://www.deendayalport.gov.in/api/berthing-status-page?populate=*"] = "deendayal.json"

    (OUT / "coal.html").write_text(
        '<html><body><a href="/sites/default/files/2026-12/msg-nov26.pdf">November 2026</a></body></html>'
    )
    index["https://coal.gov.in/public-information/monthly-statistics-at-glance"] = "coal.html"
    _pdf(OUT / "coal.pdf", ["Monthly Coal Statistics for Nov'2026", "Fixture header for parser checks."])
    index["https://coal.gov.in/sites/default/files/2026-12/msg-nov26.pdf"] = "coal.pdf"

    (OUT / "steel.html").write_text(
        '<html><body><a href="/sites/default/files/2026-12/Monthly%20Economic%20Report-%20Oct%202026.pdf">'
        "Monthly Economic Report- Oct 2026.pdf</a></body></html>"
    )
    index["https://steel.gov.in/monthly-summary"] = "steel.html"
    _pdf(OUT / "steel.pdf", [
        "Monthly Economic Report for the month of October, 2026",
        "Fixture header for parser checks.",
    ])
    index["https://steel.gov.in/sites/default/files/2026-12/Monthly%20Economic%20Report-%20Oct%202026.pdf"] = "steel.pdf"

    grid_key = (
        "POST https://webapi.grid-india.in/api/v1/file"
        "?_fileDate=2026-27&_month=12&_source=GRDW&_type=DAILY_PSP_REPORT"
    )
    (OUT / "grid.json").write_text(json.dumps([{"FileName": "NLDC_PSP_2026-12-20.pdf"}]))
    index[grid_key] = "grid.json"

    (OUT / "index.json").write_text(json.dumps(index, indent=2))
    print(f"wrote {len(index)} fixture keys to {OUT}")


if __name__ == "__main__":
    main()
