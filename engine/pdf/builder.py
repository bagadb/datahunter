"""Shared ReportLab theme for client (commercial) and personal (compact) PDFs."""
from __future__ import annotations

from dataclasses import dataclass

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm

LICENCE_FOOTER = (
    "Figures adapted/derived from official data; not official statistics; "
    "no endorsement by MoSPI, DMI/MoA&FW, the Government of India or the World Bank."
)

NAVY = colors.HexColor("#0F1C2E")
INK = colors.HexColor("#1A1A1A")
MUTED = colors.HexColor("#5C6570")
RULE = colors.HexColor("#E4E0D8")
PAPER = colors.HexColor("#F7F5F1")
RED = colors.HexColor("#B42318")
AMBER = colors.HexColor("#B45309")
GREEN = colors.HexColor("#1F7A4D")
WHITE = colors.white


@dataclass
class PdfTheme:
    mode: str  # client | personal
    title: str
    subtitle: str
    run_date: str
    version: str
    freshness_badge: str
    author: str = "Data Hunter"

    @property
    def commercial(self) -> bool:
        return self.mode == "client"


def style(name: str, **kwargs) -> ParagraphStyle:
    kwargs.setdefault("fontName", "Times-Roman" if kwargs.pop("serif", False) else "Helvetica")
    return ParagraphStyle(name, **kwargs)


def client_footer_html() -> str:
    return (
        "<b>Figures adapted/derived from official data; not official statistics; no endorsement "
        "by MoSPI, DMI/MoA&amp;FW, the Government of India or the World Bank.</b> "
        "Sources and licences: Agmarknet (DMI, MoA&amp;FW); data.gov.in daily mandi prices (GODL-India); "
        "MoSPI CPI (2024=100) and weights (Category A open access); World Bank CCKP rainfall (CC BY 4.0). "
        "Real API data only; missing = n/a, never filled."
    )


def page_size(kind: str = "portrait"):
    return landscape(A4) if kind == "landscape" else A4


def margins(mode: str) -> dict:
    if mode == "client":
        return {"left": 16 * mm, "right": 16 * mm, "top": 20 * mm, "bottom": 24 * mm}
    return {"left": 14 * mm, "right": 14 * mm, "top": 16 * mm, "bottom": 16 * mm}
