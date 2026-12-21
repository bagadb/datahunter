"""Deterministic parsers for port daily PDFs and index JSON. Unparsed fields stay None."""
from __future__ import annotations

import re
from datetime import date, datetime


def _int(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        return int(str(text).replace(",", "").strip())
    except ValueError:
        return None


def _float(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        return float(str(text).replace(",", "").strip())
    except ValueError:
        return None


def parse_paradip(text: str) -> dict:
    out = {
        "obs_date": None,
        "cargo_t": None,
        "cargo_ly_t": None,
        "month_cum_t": None,
        "berthed": None,
        "sailed": None,
        "anchorage": None,
    }
    rows = re.findall(
        r"DAYS CARGO :: DT:(\d\d)\.(\d\d)\.(\d\d) :: (\d+) MT\.\| CUM FOR (\w+)\.(\d\d) :: (\d+) MT",
        text,
    )
    if rows:
        dd, mm, yy, cargo, _mon, _yy2, cum = rows[0]
        out["obs_date"] = f"20{yy}-{mm}-{dd}"
        out["cargo_t"] = _int(cargo)
        out["month_cum_t"] = _int(cum)
        if len(rows) > 1:
            out["cargo_ly_t"] = _int(rows[1][3])
    b = re.search(r"DAYS VESSEL BERTHED :: DT:[\d.]+ :: (\d+)", text)
    s = re.search(r"DAYS VESSEL SAILOFF :: DT:[\d.]+ :: (\d+)", text)
    if b:
        out["berthed"] = _int(b.group(1))
    if s:
        out["sailed"] = _int(s.group(1))
    if "VESSELS WAITING AT ANCHORAGE" in text:
        sec = text.split("VESSELS WAITING AT ANCHORAGE", 1)[1]
        sec = sec.split("C. EXPECTED", 1)[0]
        names = re.findall(r"\b(?:MV|MT)\.\s+[A-Z0-9]", sec)
        out["anchorage"] = len(names)
    return out


def parse_jnpa(text: str) -> dict:
    out = {
        "obs_date": None,
        "teu": None,
        "cargo_t": None,
        "vessels": None,
        "yard_occupancy_pct": None,
        "berthed": None,
        "anchorage": None,
    }
    m = re.search(r"Daily Status Report As on (\d\d)/(\d\d)/(\d{4})", text)
    if m:
        out["obs_date"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    if "(A) Container" in text and "(B)" in text:
        sec_a = text.split("(A) Container", 1)[1].split("(B)", 1)[0]
        day = re.search(r"^DAY\s+.*?([\d,]+)\s*$", sec_a, re.M)
        if day:
            out["teu"] = _int(day.group(1))
    if "(B) Total Traffic" in text:
        sec_b = text.split("(B) Total Traffic", 1)[1].split("(C)", 1)[0]
        day = re.search(r"^DAY\s+.*?(\d+)\s+([\d,]+\.\d+)\s*$", sec_b, re.M)
        if day:
            out["vessels"] = _int(day.group(1))
            out["cargo_t"] = _float(day.group(2))
            out["berthed"] = out["vessels"]
    occ = re.search(r"% Occupancy\s+.*?([\d.]+)\s*$", text, re.M)
    if occ:
        out["yard_occupancy_pct"] = _float(occ.group(1))
    return out


def parse_mangalore(text: str) -> dict:
    out = {
        "obs_date": None,
        "cargo_t": None,
        "berthed": None,
        "anchorage": None,
        "day_tonnage": None,
    }
    m = re.search(r"DATE\s*:\s*(\d\d)-(\d\d)-(\d{4})", text)
    if m:
        out["obs_date"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    berth_txt = text.split("VESSELS WAITING AT ANCHORAGE", 1)[0]
    occupied = 0
    day_tons = []
    incomplete_cargo = False
    saw_quantity_row = False
    for line in berth_txt.splitlines():
        if not re.match(r"\s*\d+", line):
            continue
        if re.search(r"-{3,}", line):
            # Empty berth markers such as "-----" or "14(W) -----".
            if not re.search(r"[A-Za-z]{3,}", line):
                continue
        if not re.search(r"[A-Za-z]", line):
            continue
        occupied += 1
        if "COMPLETED" in line or re.search(r"-{3,}", line):
            continue
        triple = re.search(r"(\d+)\s+(\d+)\s+(\d+)\s+\d{1,2}/\d{1,2}(?:\s+\S+)?\s*$", line)
        if triple:
            day_tons.append(int(triple.group(1)))
            saw_quantity_row = True
        elif re.search(r"\((?:D|L)\)", line):
            # A working cargo row without a printed DAY/TOTAL/BALANCE triple is not summed.
            incomplete_cargo = True
    out["berthed"] = occupied or None
    if saw_quantity_row and not incomplete_cargo:
        out["day_tonnage"] = sum(day_tons)
        out["cargo_t"] = float(sum(day_tons))
    if "VESSELS WAITING AT ANCHORAGE" in text:
        anc = text.split("VESSELS WAITING AT ANCHORAGE", 1)[1]
        anc = anc.split("TANKERS SCHEDULED", 1)[0].split("VESSELS EXPECTED", 1)[0]
        # Serial rows count even when the vessel name wraps onto the previous line.
        anchorage = len(re.findall(r"^\s*\d+\s+\S", anc, re.M))
        out["anchorage"] = anchorage if anchorage else None
    return out


def parse_chennai_cargo(text: str) -> dict:
    out = {"obs_date": None, "cargo_t": None, "unit_note": None}
    m = re.search(r"TO\s+(\d\d)\.(\d\d)\.(\d{4})", text)
    if m:
        out["obs_date"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    # Prefer an explicit total if the sheet states one; otherwise leave cargo n/a.
    tot = re.search(
        r"(?:TOTAL|Total)[^\n]{0,48}?([\d,]+(?:\.\d+)?)\s*(?:TONNES|TONS|MT|T)\b",
        text,
        re.I,
    )
    if tot:
        out["cargo_t"] = _float(tot.group(1))
        out["unit_note"] = "tonnes, as printed on cargohandled.pdf"
    return out


def parse_chennai_position(text: str) -> dict:
    out = {"obs_date": None, "berthed": None, "anchorage": None}
    m = re.search(r"VESSEL POSITION ON\s+(\d\d)/(\d\d)/(\d{4})", text)
    if m:
        out["obs_date"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    if text.strip():
        # Count vessel-like rows; if the layout is unfamiliar, leave n/a.
        berthed = len(re.findall(r"\b(?:MV|MT)\.?\s+[A-Z]", text))
        out["berthed"] = berthed or None
    return out


def parse_deendayal(payload: dict) -> dict:
    out = {"obs_date": None, "berthing_lists": None, "updated_at": None}
    data = payload.get("data") if isinstance(payload, dict) else None
    node = data if isinstance(data, dict) else payload
    if not isinstance(node, dict):
        return out
    attrs = node.get("attributes") if isinstance(node.get("attributes"), dict) else node
    out["updated_at"] = attrs.get("updatedAt") or attrs.get("updated_at")
    lists = attrs.get("berthing_list") or attrs.get("berthing_lists") or []
    if isinstance(lists, dict):
        lists = lists.get("data") or []
    if isinstance(lists, list):
        out["berthing_lists"] = len(lists)
        dates = []
        for item in lists:
            row = item.get("attributes") if isinstance(item, dict) and "attributes" in item else item
            if isinstance(row, dict):
                d = row.get("berthing_date") or row.get("date")
                if d:
                    dates.append(str(d)[:10])
        if dates:
            out["obs_date"] = max(dates)
    if out["updated_at"] and not out["obs_date"]:
        out["obs_date"] = str(out["updated_at"])[:10]
    return out


def parse_chennai_index(payload) -> list[dict]:
    rows = []
    if isinstance(payload, dict):
        payload = payload.get("data") or payload.get("reports") or payload.get("files") or payload
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, str):
                rows.append({"name": item, "url": item})
            elif isinstance(item, dict):
                url = item.get("url") or item.get("file") or item.get("path") or item.get("link")
                name = item.get("name") or item.get("report") or (url.rsplit("/", 1)[-1] if url else None)
                if url or name:
                    rows.append({"name": name, "url": url})
    return rows


def find_pdf_links(html: str, pattern: str) -> list[str]:
    return re.findall(pattern, html, flags=re.I)


def parse_coal_month(text: str) -> str | None:
    m = re.search(r"Monthly Coal Statistics for\s+([A-Za-z]{3})'?(\d{2,4})", text)
    if not m:
        return None
    mon = m.group(1).title()
    year = m.group(2)
    if len(year) == 2:
        year = "20" + year
    try:
        dt = datetime.strptime(f"01 {mon} {year}", "%d %b %Y")
        return dt.strftime("%Y-%m")
    except ValueError:
        return None


def parse_steel_month(text: str) -> str | None:
    m = re.search(r"Monthly Economic Report for the month of\s+([A-Za-z]+),?\s+(\d{4})", text)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"01 {m.group(1)} {m.group(2)}", "%d %B %Y")
        return dt.strftime("%Y-%m")
    except ValueError:
        return None


def iso_or_none(value) -> str | None:
    if not value:
        return None
    text = str(value)[:10]
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None
