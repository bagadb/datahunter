"""Fetch and archive daily port PDFs plus monthly trade context.

Missing endpoints stay missing. Nothing is imputed.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urljoin

from engine.ingestion.http import FetchError
from engine.ingestion.pdf import PdfExtractError, extract_text_from_bytes
from products.trade_intelligence.parsers import (
    find_pdf_links,
    parse_chennai_cargo,
    parse_chennai_index,
    parse_chennai_position,
    parse_coal_month,
    parse_deendayal,
    parse_jnpa,
    parse_mangalore,
    parse_paradip,
    parse_steel_month,
)


def _pdf_dir(ctx):
    path = ctx.snapshot_dir / "pdfs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _fetch_pdf(ctx, url: str, archive_name: str) -> tuple[bytes | None, str | None, str | None]:
    try:
        content = ctx.http.get_bytes(url, filename=archive_name)
    except FetchError as exc:
        return None, None, str(exc)
    try:
        _path, text = extract_text_from_bytes(content, _pdf_dir(ctx), archive_name)
    except PdfExtractError as exc:
        return content, None, str(exc)
    return content, text, None


def _try_pdfs(ctx, urls: list[str], archive_name: str):
    last_err = None
    for url in urls:
        content, text, err = _fetch_pdf(ctx, url, archive_name)
        if text:
            return url, text, None
        last_err = err
    return None, None, last_err


def fetch_paradip(ctx) -> dict:
    cfg = ctx.config["sources"]
    days = int(ctx.config["thresholds"].get("history_days", 7))
    rows = []
    latest = None
    errors = []
    for i in range(days):
        held = ctx.run_date - timedelta(days=i)
        # Paradip file dtrDDMM held on that calendar day covers the previous traffic day.
        url = cfg["paradip_pdf"].format(yyyy=held.strftime("%Y"), mm=held.strftime("%m"), ddmm=held.strftime("%d%m"))
        name = f"paradip_{held.isoformat()}.pdf"
        _content, text, err = _fetch_pdf(ctx, url, name)
        if not text:
            errors.append(f"{held.isoformat()}: {err}")
            continue
        parsed = parse_paradip(text)
        parsed.update({"port": "paradip", "source_url": url, "archive": name, "held_on": held.isoformat()})
        rows.append(parsed)
        if latest is None:
            latest = parsed
    ok = latest is not None and latest.get("cargo_t") is not None
    ctx.freshness.record(
        "paradip",
        endpoint=cfg["paradip_pdf"],
        last_updated=(latest or {}).get("obs_date"),
        ok=ok,
        files=len(rows),
        errors=errors[:5],
        registry="DH-0874",
    )
    return {"rows": rows, "latest": latest, "errors": errors}


def fetch_jnpa(ctx) -> dict:
    page = ctx.config["sources"]["jnpa_page"]
    latest = None
    err = None
    pdf_url = None
    try:
        html = ctx.http.get_text(page, filename="jnpa_daily_status.html")
        links = find_pdf_links(html, r'https?://[^"\']+Daily_Status_\d+\.pdf')
        if not links:
            rel = find_pdf_links(html, r'[^"\']*Daily_Status_\d+\.pdf')
            links = [urljoin(page, x) for x in rel]
        if not links:
            raise FetchError("JNPA page listed no Daily_Status PDF")
        pdf_url = sorted(set(links))[-1]
        _content, text, perr = _fetch_pdf(ctx, pdf_url, f"jnpa_{ctx.run_id}.pdf")
        if not text:
            raise FetchError(perr or "JNPA PDF extract failed")
        latest = parse_jnpa(text)
        latest.update({"port": "jnpa", "source_url": pdf_url, "archive": f"jnpa_{ctx.run_id}.pdf"})
    except FetchError as exc:
        err = str(exc)
    ctx.freshness.record(
        "jnpa",
        endpoint=page,
        last_updated=(latest or {}).get("obs_date"),
        ok=bool(latest and latest.get("cargo_t") is not None),
        pdf=pdf_url,
        error=err,
        registry="DH-0872",
    )
    return {"latest": latest, "error": err}


def fetch_mangalore(ctx) -> dict:
    cfg = ctx.config["sources"]
    days = int(ctx.config["thresholds"].get("history_days", 7))
    rows = []
    errors = []
    for i in range(days):
        day = ctx.run_date - timedelta(days=i)
        stamp = day.strftime("%d-%m-%Y")
        urls = [
            cfg["mangalore_pdf"].format(dd=day.strftime("%d"), mm=day.strftime("%m"), yyyy=day.strftime("%Y")),
            cfg["mangalore_pdf_alt"].format(dd=day.strftime("%d"), mm=day.strftime("%m"), yyyy=day.strftime("%Y")),
        ]
        name = f"mangalore_{day.isoformat()}.pdf"
        url, text, err = _try_pdfs(ctx, urls, name)
        if not text:
            errors.append(f"{day.isoformat()}: {err}")
            continue
        parsed = parse_mangalore(text)
        parsed.update({"port": "mangalore", "source_url": url, "archive": name})
        rows.append(parsed)
    latest = rows[0] if rows else None
    ctx.freshness.record(
        "mangalore",
        endpoint=cfg["mangalore_pdf"],
        last_updated=(latest or {}).get("obs_date"),
        ok=bool(latest and (latest.get("berthed") is not None or latest.get("anchorage") is not None)),
        files=len(rows),
        errors=errors[:5],
        registry="DH-2176",
    )
    return {"rows": rows, "latest": latest, "errors": errors}


def fetch_chennai(ctx) -> dict:
    cfg = ctx.config["sources"]
    latest = {"port": "chennai", "obs_date": None, "cargo_t": None, "berthed": None, "anchorage": None}
    err = None
    try:
        index = ctx.http.get_json(cfg["chennai_index"])
        links = parse_chennai_index(index)
    except FetchError as exc:
        links = []
        err = str(exc)
    # Fall back to the documented static filenames when the index is unreachable.
    wanted = {"pos": cfg["chennai_pdf"].format(name="pos"), "cargohandled": cfg["chennai_pdf"].format(name="cargohandled")}
    for item in links:
        name = str(item.get("name") or "")
        url = item.get("url")
        if not url:
            continue
        if "cargo" in name.lower():
            wanted["cargohandled"] = url
        if name.lower() in {"pos", "pos.pdf"} or "position" in name.lower():
            wanted["pos"] = url
    cargo_text = pos_text = None
    _c, cargo_text, cargo_err = _fetch_pdf(ctx, wanted["cargohandled"], f"chennai_cargo_{ctx.run_id}.pdf")
    _p, pos_text, pos_err = _fetch_pdf(ctx, wanted["pos"], f"chennai_pos_{ctx.run_id}.pdf")
    if cargo_text:
        parsed = parse_chennai_cargo(cargo_text)
        latest.update({k: v for k, v in parsed.items() if v is not None})
    if pos_text:
        parsed = parse_chennai_position(pos_text)
        if parsed.get("obs_date"):
            latest["obs_date"] = parsed["obs_date"]
        if parsed.get("berthed") is not None:
            latest["berthed"] = parsed["berthed"]
    if cargo_text or pos_text:
        latest["source_url"] = wanted["pos"] if pos_text else wanted["cargohandled"]
    if not cargo_text and not pos_text:
        err = err or cargo_err or pos_err
    ctx.freshness.record(
        "chennai",
        endpoint=cfg["chennai_index"],
        last_updated=latest.get("obs_date"),
        ok=bool(cargo_text or pos_text),
        error=err,
        registry="DH-1591",
    )
    return {"latest": latest if (cargo_text or pos_text) else None, "error": err}


def fetch_deendayal(ctx) -> dict:
    url = ctx.config["sources"]["deendayal_json"]
    latest = None
    err = None
    try:
        payload = ctx.http.get_json(url)
        latest = parse_deendayal(payload)
        latest.update({"port": "deendayal", "source_url": url})
    except FetchError as exc:
        err = str(exc)
    ctx.freshness.record(
        "deendayal",
        endpoint=url,
        last_updated=(latest or {}).get("obs_date") or ((latest or {}).get("updated_at") or "")[:10] or None,
        ok=latest is not None,
        error=err,
        registry="DH-1567",
    )
    return {"latest": latest, "error": err}


def _latest_pdf_from_index(html: str, base: str, pattern: str) -> str | None:
    links = find_pdf_links(html, pattern)
    if not links:
        return None
    return urljoin(base, links[0])


def fetch_coal(ctx) -> dict:
    url = ctx.config["sources"]["coal_index"]
    month = None
    err = None
    pdf = None
    try:
        html = ctx.http.get_text(url, filename="coal_index.html")
        pdf = _latest_pdf_from_index(html, url, r'href=["\']([^"\']*msg-[^"\']+\.pdf)["\']')
        if not pdf:
            raise FetchError("coal index listed no monthly PDF")
        _c, text, perr = _fetch_pdf(ctx, pdf, f"coal_{ctx.run_id}.pdf")
        if not text:
            raise FetchError(perr or "coal PDF extract failed")
        month = parse_coal_month(text)
    except FetchError as exc:
        err = str(exc)
    ctx.freshness.record("coal", endpoint=url, last_updated=month, ok=month is not None, pdf=pdf, error=err, registry="DH-1592")
    return {"month": month, "pdf": pdf, "error": err}


def fetch_steel(ctx) -> dict:
    url = ctx.config["sources"]["steel_index"]
    month = None
    err = None
    pdf = None
    try:
        html = ctx.http.get_text(url, filename="steel_index.html")
        pdf = _latest_pdf_from_index(html, url, r'href=["\']([^"\']*Monthly[^"\']+\.pdf)["\']')
        if not pdf:
            raise FetchError("steel index listed no monthly PDF")
        _c, text, perr = _fetch_pdf(ctx, pdf, f"steel_{ctx.run_id}.pdf")
        if not text:
            raise FetchError(perr or "steel PDF extract failed")
        month = parse_steel_month(text)
    except FetchError as exc:
        err = str(exc)
    ctx.freshness.record("steel", endpoint=url, last_updated=month, ok=month is not None, pdf=pdf, error=err, registry="DH-1593")
    return {"month": month, "pdf": pdf, "error": err}


def fetch_grid(ctx) -> dict:
    url = ctx.config["sources"]["grid_file"]
    month = ctx.run_date.strftime("%m")
    fy_start = ctx.run_date.year if ctx.run_date.month >= 4 else ctx.run_date.year - 1
    payload = {
        "_source": "GRDW",
        "_type": "DAILY_PSP_REPORT",
        "_fileDate": f"{fy_start}-{str(fy_start + 1)[-2:]}",
        "_month": month,
    }
    latest = None
    err = None
    try:
        data = ctx.http.post_json(url, payload)
        files = data if isinstance(data, list) else (data.get("data") or data.get("files") or [])
        names = []
        for item in files:
            if isinstance(item, dict):
                names.append(item.get("FileName") or item.get("fileName") or item.get("name") or "")
            elif isinstance(item, str):
                names.append(item)
        names = [n for n in names if n]
        if names:
            latest = sorted(names)[-1]
    except FetchError as exc:
        err = str(exc)
    ctx.freshness.record(
        "grid_india",
        endpoint=url,
        last_updated=latest,
        ok=latest is not None,
        error=err,
        registry="DH-1443",
    )
    return {"latest_file": latest, "error": err}


def _skipped(ctx, source: str, registry: str | None = None) -> dict:
    ctx.freshness.record(
        source,
        endpoint=None,
        last_updated=None,
        ok=False,
        skipped=True,
        fetch_status="disabled",
        registry=registry,
    )
    return {"latest": None, "rows": [], "error": "source turned off", "skipped": True}


def fetch_all(ctx) -> dict:
    fetchers = {
        "paradip": (fetch_paradip, "DH-0874"),
        "jnpa": (fetch_jnpa, "DH-0872"),
        "mangalore": (fetch_mangalore, "DH-2176"),
        "chennai": (fetch_chennai, "DH-1591"),
        "deendayal": (fetch_deendayal, "DH-1567"),
        "coal": (fetch_coal, "DH-1592"),
        "steel": (fetch_steel, "DH-1593"),
        "grid": (fetch_grid, "DH-1443"),
    }
    out = {}
    for name, (fn, registry) in fetchers.items():
        source_key = "grid_india" if name == "grid" else name
        if ctx.source_enabled(source_key):
            out[name] = fn(ctx)
        else:
            print(f"{name}: skipped (source turned off)")
            out[name] = _skipped(ctx, source_key, registry)
    return out
