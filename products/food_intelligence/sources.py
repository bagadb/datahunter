"""Agmarknet, MoSPI CPI, data.gov.in freshness, World Bank CCKP fetchers.

Uses engine.ingestion for retry/backoff (429/5xx), raw snapshots, and fixtures.
"""
from __future__ import annotations

import io
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

from engine.ingestion.http import FetchError

MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
PACE_MIN_S = 0.25
PACE_MAX_S = 0.5


def pace_live_source(http, base_s: float = 0.0) -> float:
    """Jitter live Agmarknet / data.gov.in calls to reduce HTTP 429s."""
    if getattr(http, "fixtures", None) is not None:
        return 0.0
    delay = float(base_s) + random.uniform(PACE_MIN_S, PACE_MAX_S)
    time.sleep(delay)
    return delay


def commodities_from_config(cfg: dict) -> list[tuple]:
    return [(c["label"], int(c["agmarknet_id"]), c["agmarknet_name"], c["cpi_item"]) for c in cfg["commodities"]]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def month_list(n, today):
    y, m, out = today.year, today.month, []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return sorted(out)


def agmarknet_commodity_names(http, cfg):
    d = http.get_json(cfg["sources"]["agmarknet_filters"])
    return {c["cmdt_id"]: c["cmdt_name"].strip() for c in d["data"]["cmdt_data"]}


def agmarknet_month(http, cfg, cmdt_id, year, month):
    params = {"report_mode": "Statewise", "commodity": cmdt_id, "year": year, "month": month}
    d = http.get_json(cfg["sources"]["agmarknet_monthly"], params=params)
    if not d.get("success"):
        raise FetchError(f"agmarknet {cmdt_id} {year}-{month}: {d.get('message')}")
    m = MONTHS[month - 1]
    pm_y, pm = (year, month - 1) if month > 1 else (year - 1, 12)
    k_now = f"prices_{m}_{year}"
    k_prev = f"prices_{MONTHS[pm - 1]}_{pm_y}"
    k_ly = f"prices_{m}_{year - 1}"
    rows = []
    for r in d.get("rows", []):
        rows.append({
            "state": r.get("state"),
            "price": _num(r.get(k_now)),
            "price_prev_month": _num(r.get(k_prev)),
            "price_prev_year": _num(r.get(k_ly)),
            "mom_pct": _num(r.get("change_over_previous_month")),
            "yoy_pct": _num(r.get("change_over_previous_year")),
        })
    avg = d.get("average") or {}
    average = {
        "price": _num(avg.get(k_now)),
        "price_prev_month": _num(avg.get(k_prev)),
        "price_prev_year": _num(avg.get(k_ly)),
    }
    return pd.DataFrame(rows), average


def _prev_month(year: int, month: int) -> tuple[int, int]:
    return (year, month - 1) if month > 1 else (year - 1, 12)


def agmarknet_month_cache_dir(workdir: Path) -> Path:
    path = Path(workdir) / "data" / "food_intelligence" / "agmarknet_months"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _closed_month_cache_path(cache_dir: Path, cmdt_id: int, year: int, month: int) -> Path:
    return Path(cache_dir) / f"{cmdt_id}_{year}_{month:02d}.json"


def _month_needs_live_fetch(year: int, month: int, run_date: date | None) -> bool:
    """Current and previous calendar months can still revise; older months do not."""
    if run_date is None:
        return True
    current = (run_date.year, run_date.month)
    previous = _prev_month(*current)
    return (year, month) in {current, previous}


def fetch_agmarknet(http, cfg, commodities, months, status, workers=3, polite=True, cache_dir=None, run_date=None):
    jobs = [(c, y, m) for c in commodities for (y, m) in months]
    nat, st, errors = [], [], []
    cache_hits = 0
    live_calls = 0

    def work(job):
        nonlocal cache_hits, live_calls
        (label, cid, _, _), y, m = job
        cached_path = _closed_month_cache_path(cache_dir, cid, y, m) if cache_dir else None
        if (
            cached_path is not None
            and cached_path.exists()
            and not _month_needs_live_fetch(y, m, run_date)
            and getattr(http, "fixtures", None) is None
        ):
            try:
                payload = json.loads(cached_path.read_text())
                sdf = pd.DataFrame(payload.get("rows") or [])
                avg = payload.get("average") or {}
                cache_hits += 1
                return label, y, m, sdf, avg, None
            except Exception:  # noqa: BLE001
                pass
        if polite:
            pace_live_source(http)
        try:
            sdf, avg = agmarknet_month(http, cfg, cid, y, m)
            live_calls += 1
            if cached_path is not None and getattr(http, "fixtures", None) is None:
                cached_path.write_text(json.dumps({
                    "rows": sdf.to_dict("records") if sdf is not None else [],
                    "average": avg,
                }, default=str))
            return label, y, m, sdf, avg, None
        except Exception as e:  # noqa: BLE001
            return label, y, m, None, None, str(e)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for label, y, m, sdf, avg, err in ex.map(work, jobs):
            if err:
                errors.append(f"{label} {y}-{m:02d}: {err}")
                continue
            nat.append({"label": label, "year": y, "month": m, **avg})
            if sdf is not None and len(sdf):
                sdf = sdf.assign(label=label, year=y, month=m)
                st.append(sdf)
    status["agmarknet"] = {
        "endpoint": cfg["sources"]["agmarknet_monthly"],
        "calls": len(jobs), "failed": len(errors), "errors": errors[:10],
        "ok": len(errors) < len(jobs),
        "last_updated": f"{months[-1][0]}-{months[-1][1]:02d}" if months else None,
        "cache_hits": cache_hits,
        "live_calls": live_calls,
    }
    states = pd.concat(st, ignore_index=True) if st else pd.DataFrame()
    return pd.DataFrame(nat), states


def fetch_datagovin_snapshot(http, cfg, commodities, status, polite=True):
    key = os.environ.get("DATAGOVIN_API_KEY") or cfg["sources"]["datagovin_sample_key"]
    using_sample = key == cfg["sources"]["datagovin_sample_key"]
    out, errors = [], []
    latest_updated = None
    for label, _, ag_name, _ in commodities:
        params = {"api-key": key, "format": "json", "limit": 10, "filters[commodity]": ag_name}
        try:
            d = http.get_json(cfg["sources"]["datagovin_resource"], params=params)
            recs = d.get("records", [])
            latest_updated = d.get("updated_date") or latest_updated
            out.append({
                "label": label,
                "dgi_reports_today": d.get("total"),
                "dgi_latest_arrival_date": max((r.get("arrival_date") for r in recs), default=None,
                                               key=lambda s: tuple(reversed(s.split("/"))) if s else ()),
                "dgi_file_updated": d.get("updated_date"),
            })
        except Exception as e:  # noqa: BLE001
            errors.append(f"{label}: {e}")
        if polite:
            pace_live_source(http, base_s=1.5)
    status["data_gov_in"] = {
        "endpoint": cfg["sources"]["datagovin_resource"],
        "key": "public sample key (10 rows/call)" if using_sample else "DATAGOVIN_API_KEY",
        "calls": len(commodities), "failed": len(errors), "errors": errors[:5],
        "ok": len(out) > 0,
        "last_updated": latest_updated,
    }
    return pd.DataFrame(out)


def _cpi_page(http, cfg, params):
    base = {"base_year": 2024, "series": "Current", "state_code": 1, "limit": 100}
    return http.get_json(cfg["sources"]["mospi_cpi"], params={**base, **params})


def cpi_latest_month(http, cfg, today):
    for y in (today.year, today.year - 1):
        d = _cpi_page(http, cfg, {"year": y, "item_code": 1})
        months = {r["month"].lower() for r in d.get("data", [])}
        if months:
            m = max(MONTHS.index(x) + 1 for x in months)
            return y, m
    raise FetchError("No CPI data found for this or last year")


def cpi_item_numeric_codes(http, cfg, year, month):
    items, page = {}, 1
    while True:
        d = _cpi_page(http, cfg, {"year": year, "month_code": month, "page": page})
        for r in d.get("data", []):
            if r.get("item"):
                items[r["code"]] = r["item"].strip()
        if page >= d.get("meta_data", {}).get("totalPages", 1):
            break
        page += 1
    ordered = sorted(items.items())
    return {name: i + 1 for i, (_, name) in enumerate(ordered)}


def fetch_cpi(http, cfg, commodities, status, today):
    try:
        y, m = cpi_latest_month(http, cfg, today)
        codes = cpi_item_numeric_codes(http, cfg, y, m)
        rows, errors = [], []
        for label, _, _, item in commodities:
            n = codes.get(item)
            if not n:
                errors.append(f"{item}: not in CPI basket list")
                continue
            for yy in (y - 1, y):
                d = _cpi_page(http, cfg, {"year": yy, "item_code": n})
                for r in d.get("data", []):
                    if (r.get("item") or "").strip() != item:
                        errors.append(f"{item}: code {n} returned {r.get('item')}")
                        break
                    rows.append({"label": label, "cpi_item": item, "cpi_code": r["code"],
                                 "year": int(r["year"]), "month": MONTHS.index(r["month"].lower()) + 1,
                                 "sector": r["sector"], "index": _num(r["index"]),
                                 "inflation": _num(r["inflation"])})
        d = _cpi_page(http, cfg, {"year": y, "month_code": m, "page": 1})
        head = [r for r in d["data"] if r["sector"] == "Combined" and not r.get("item")
                and (r.get("code") in (None, "01", "01.1"))]
        headline = pd.DataFrame([{"series": r.get("group") or r.get("division"),
                                  "code": r.get("code"), "index": _num(r["index"]),
                                  "inflation": _num(r["inflation"])} for r in head])
        status["mospi_cpi"] = {"endpoint": cfg["sources"]["mospi_cpi"], "latest": f"{y}-{m:02d}",
                               "errors": errors[:10], "ok": bool(rows), "last_updated": f"{y}-{m:02d}"}
        return pd.DataFrame(rows), headline, (y, m)
    except Exception as e:  # noqa: BLE001
        status["mospi_cpi"] = {"endpoint": cfg["sources"]["mospi_cpi"], "ok": False, "errors": [str(e)],
                               "last_updated": None}
        return pd.DataFrame(), pd.DataFrame(), None


def fetch_cpi_weights(http, cfg, status):
    try:
        raw = http.get_bytes(cfg["sources"]["cpi_weights_xlsx"], filename="Annex_5.3.xlsx")
        df = pd.read_excel(io.BytesIO(raw), sheet_name="5.3d", header=3)
        df.columns = [str(c).strip().rstrip("*").strip() for c in df.columns]
        w = (df.groupby(["Item Code", "Item Name"])["Share in All India"].sum()
               .reset_index().rename(columns={"Item Code": "cpi_code", "Item Name": "cpi_item",
                                              "Share in All India": "cpi_weight_pct"}))
        w["cpi_item"] = w["cpi_item"].str.strip()
        status["cpi_weights"] = {"endpoint": cfg["sources"]["cpi_weights_xlsx"], "ok": True,
                                 "total_weight_pct": round(float(w.cpi_weight_pct.sum()), 2),
                                 "last_updated": "CPI-2024-weights"}
        return w
    except Exception as e:  # noqa: BLE001
        status["cpi_weights"] = {"endpoint": cfg["sources"]["cpi_weights_xlsx"], "ok": False,
                                 "errors": [str(e)], "last_updated": None}
        return pd.DataFrame(columns=["cpi_code", "cpi_item", "cpi_weight_pct"])


def fetch_rainfall(http, cfg, status, today):
    tried = []
    cands = [cfg["sources"]["cckp_collection"].format(end=y) for y in range(today.year, today.year - 4, -1)]
    cands.append(cfg["sources"]["cckp_fallback_cru"])
    for coll in cands:
        url = f"{cfg['sources']['cckp_base']}{coll}/IND"
        tried.append(coll)
        try:
            d = http.get_json(url, params={"_format": "json"})
            series = (d.get("data") or {}).get("IND") if isinstance(d.get("data"), dict) else None
            if series:
                s = pd.Series(series, dtype=float).sort_index()
                status["cckp"] = {"endpoint": url, "ok": True, "last_month": s.index[-1],
                                  "last_updated": str(s.index[-1])}
                return s, coll
        except Exception:  # noqa: BLE001
            continue
    status["cckp"] = {"ok": False, "errors": [f"no data in {tried}"], "last_updated": None}
    return pd.Series(dtype=float), None


def fetch_all(ctx):
    cfg = ctx.config
    commodities = commodities_from_config(cfg)
    status = {}
    try:
        names = agmarknet_commodity_names(ctx.http, cfg)
        bad = [c for c in commodities if names.get(c[1]) != c[2]]
        for c in bad:
            print(f"! Agmarknet id {c[1]} is now '{names.get(c[1])}', expected '{c[2]}' -> dropping {c[0]}")
        commodities = [c for c in commodities if c not in bad]
    except Exception as e:  # noqa: BLE001
        print("! could not validate Agmarknet ids:", e)

    months = month_list(int(cfg["thresholds"]["mandi_months"]), ctx.run_date)
    if ctx.source_enabled("agmarknet"):
        print(f"Agmarknet: {len(commodities)} commodities x {len(months)} months ...")
        nat_raw, states = fetch_agmarknet(
            ctx.http, cfg, commodities, months, status,
            workers=int(cfg["thresholds"].get("agmarknet_workers", 3)),
            polite=ctx.offline_fixtures is None,
            cache_dir=agmarknet_month_cache_dir(ctx.workdir),
            run_date=ctx.run_date,
        )
    else:
        print("Agmarknet: skipped (source turned off)")
        nat_raw, states = pd.DataFrame(), pd.DataFrame()
        status["agmarknet"] = {"ok": False, "skipped": True, "last_updated": None, "fetch_status": "disabled"}
    if ctx.source_enabled("mospi_cpi"):
        print("MoSPI CPI ...")
        cpi, headline, cpi_ym = fetch_cpi(ctx.http, cfg, commodities, status, ctx.run_date)
    else:
        print("MoSPI CPI: skipped (source turned off)")
        cpi, headline, cpi_ym = pd.DataFrame(), pd.DataFrame(), None
        status["mospi_cpi"] = {"ok": False, "skipped": True, "last_updated": None, "fetch_status": "disabled"}
    if ctx.source_enabled("cpi_weights"):
        weights = fetch_cpi_weights(ctx.http, cfg, status)
    else:
        weights = pd.DataFrame(columns=["cpi_code", "cpi_item", "cpi_weight_pct"])
        status["cpi_weights"] = {"ok": False, "skipped": True, "last_updated": None, "fetch_status": "disabled"}
    if ctx.source_enabled("cckp"):
        print("World Bank CCKP rainfall ...")
        rain, rain_coll = fetch_rainfall(ctx.http, cfg, status, ctx.run_date)
    else:
        rain, rain_coll = pd.Series(dtype=float), None
        status["cckp"] = {"ok": False, "skipped": True, "last_updated": None, "fetch_status": "disabled"}
    if ctx.source_enabled("data_gov_in"):
        print("data.gov.in daily snapshot (freshness only) ...")
        dgi = fetch_datagovin_snapshot(ctx.http, cfg, commodities, status, polite=ctx.offline_fixtures is None)
    else:
        dgi = pd.DataFrame()
        status["data_gov_in"] = {"ok": False, "skipped": True, "last_updated": None, "fetch_status": "disabled"}

    for key, row in status.items():
        ctx.freshness.record(
            key,
            endpoint=row.get("endpoint"),
            last_updated=row.get("last_updated") or row.get("latest") or row.get("last_month"),
            ok=bool(row.get("ok")),
            **{k: v for k, v in row.items() if k not in ("endpoint", "ok", "last_updated")},
        )
    return {
        "commodities": commodities,
        "nat_raw": nat_raw,
        "states": states,
        "cpi": cpi,
        "headline": headline,
        "cpi_ym": cpi_ym,
        "weights": weights,
        "rain": rain,
        "rain_coll": rain_coll,
        "dgi": dgi,
        "status": status,
        "months": months,
    }
