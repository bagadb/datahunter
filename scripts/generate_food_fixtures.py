#!/usr/bin/env python3
"""Build offline fixtures for food_intelligence so tests never hit live APIs."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from engine.ingestion.http import FixtureStore
from products.food_intelligence.sources import MONTHS, commodities_from_config
import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "food_intelligence"
CFG = yaml.safe_load((ROOT / "products" / "food_intelligence" / "config.yaml").read_text())
COMMODITIES = commodities_from_config(CFG)
STATES = ["Maharashtra", "Uttar Pradesh", "Madhya Pradesh", "Gujarat", "Karnataka", "Rajasthan", "Punjab", "West Bengal"]
RUN_YEAR, RUN_MONTH = 2026, 12
CPI_YEAR, CPI_MONTH = 2026, 11

# Latest-month design: mom %, yoy now %, yoy at CPI month %, n_states, drop prev-year
DESIGN = {
    "Onion": dict(mom=-8.0, yoy=-12.0, yoy_cpi=-4.0, n=8),
    "Tomato": dict(mom=-3.0, yoy=-6.0, yoy_cpi=-2.0, n=8),
    "Potato": dict(mom=2.4, yoy=4.0, yoy_cpi=1.0, n=8),
    "Tur/Arhar (whole)": dict(mom=1.8, yoy=-3.0, yoy_cpi=2.5, n=8),  # EASING base effect
    "Chana (whole)": dict(mom=0.4, yoy=1.2, yoy_cpi=0.8, n=8),
    "Chana dal": dict(mom=1.6, yoy=3.0, yoy_cpi=1.0, n=3),  # thin WATCH
    "Moong (whole)": dict(mom=-1.2, yoy=-2.0, yoy_cpi=-0.5, n=8),
    "Urad (whole)": dict(mom=-0.8, yoy=-1.5, yoy_cpi=-0.4, n=8),
    "Masur (whole)": dict(mom=0.6, yoy=1.0, yoy_cpi=0.4, n=8),
    "Rice": dict(mom=1.1, yoy=2.2, yoy_cpi=1.4, n=8),
    "Wheat": dict(mom=0.5, yoy=1.8, yoy_cpi=1.1, n=8),
    "Wheat atta": dict(mom=None, yoy=None, yoy_cpi=None, n=1, no_ly=True),
    "Mustard oil": dict(mom=1.4, yoy=-2.5, yoy_cpi=1.8, n=8),  # EASING base effect
    "Groundnut": dict(mom=-1.0, yoy=-1.8, yoy_cpi=-0.6, n=8),
    "Garlic": dict(mom=2.1, yoy=-4.0, yoy_cpi=1.5, n=8),  # EASING base effect
    "Green chilli": dict(mom=-1.1, yoy=-2.4, yoy_cpi=-0.8, n=6),
    "Dry chillies": dict(mom=-2.2, yoy=-5.0, yoy_cpi=-1.5, n=8),
    "Ginger (green)": dict(mom=-1.5, yoy=-3.2, yoy_cpi=-1.0, n=8),
    "Banana": dict(mom=-0.9, yoy=-1.4, yoy_cpi=-0.3, n=8),
    "Apple": dict(mom=-0.04, yoy=3.5, yoy_cpi=0.4, n=8),  # WATCH YoY-driven, flat MoM
    "Sugar": dict(mom=-0.6, yoy=-1.1, yoy_cpi=-0.2, n=8),
}

WEIGHTS = {
    "Onion": 1.20, "Tomato": 1.05, "Potato": 1.10, "Arhar, tur": 0.85, "Gram: whole": 0.40,
    "Gram: split": 0.55, "Moong": 0.35, "Urd": 0.32, "Masur": 0.28, "Rice": 4.80,
    "Wheat": 2.10, "Wheat atta": 2.56, "Mustard oil": 1.15, "Groundnut": 0.30, "Garlic": 0.22,
    "Green chillies": 0.18, "Dry chillies": 0.36, "Ginger": 0.16, "Banana": 0.42, "Apple": 0.20,
    "Sugar": 1.05,
}


def ym_iter(start=201901, end=202612):
    y, m = divmod(start, 100)
    while y * 100 + m <= end:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def price_panel():
    """Deterministic state prices. Latest month encodes DESIGN mom/yoy."""
    rows = []
    for i, (label, cid, ag, item) in enumerate(COMMODITIES):
        d = DESIGN[label]
        n = d["n"]
        states = STATES[:n]
        base = 1800 + i * 70
        for y, m in ym_iter():
            t = (y - 2019) * 12 + m
            seasonal = 1 + 0.04 * math.sin(2 * math.pi * m / 12)
            trend = 1 + 0.002 * t
            for j, st in enumerate(states):
                px = base * seasonal * trend * (1 + 0.01 * j)
                rows.append({"label": label, "cid": cid, "state": st, "year": y, "month": m, "price": round(px, 2)})
    df = pd.DataFrame(rows)
    # Overwrite latest month and CPI month so DESIGN mom/yoy hold on matched-state means.
    for label, d in DESIGN.items():
        if d.get("no_ly"):
            continue
        mask_now = (df.label == label) & (df.year == RUN_YEAR) & (df.month == RUN_MONTH)
        mask_prev = (df.label == label) & (df.year == RUN_YEAR) & (df.month == RUN_MONTH - 1)
        mask_ly = (df.label == label) & (df.year == RUN_YEAR - 1) & (df.month == RUN_MONTH)
        mask_cpi = (df.label == label) & (df.year == CPI_YEAR) & (df.month == CPI_MONTH)
        mask_cpi_ly = (df.label == label) & (df.year == CPI_YEAR - 1) & (df.month == CPI_MONTH)
        prev_mean = df.loc[mask_prev, "price"].mean()
        ly_mean = df.loc[mask_ly, "price"].mean()
        now_from_mom = prev_mean * (1 + d["mom"] / 100)
        now_from_yoy = ly_mean * (1 + d["yoy"] / 100)
        # Prefer mom target; scale last-year prices so YoY also matches.
        scale = now_from_mom / df.loc[mask_now, "price"].mean()
        df.loc[mask_now, "price"] = (df.loc[mask_now, "price"] * scale).round(2)
        target_ly = df.loc[mask_now, "price"].mean() / (1 + d["yoy"] / 100)
        df.loc[mask_ly, "price"] = (df.loc[mask_ly, "price"] * (target_ly / df.loc[mask_ly, "price"].mean())).round(2)
        # CPI-month YoY
        cpi_now = df.loc[mask_cpi, "price"].mean()
        target_cpi_ly = cpi_now / (1 + d["yoy_cpi"] / 100)
        df.loc[mask_cpi_ly, "price"] = (df.loc[mask_cpi_ly, "price"] * (target_cpi_ly / df.loc[mask_cpi_ly, "price"].mean())).round(2)
    return df


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1))


def main():
    if OUT.exists():
        for p in OUT.rglob("*"):
            if p.is_file():
                p.unlink()
    OUT.mkdir(parents=True, exist_ok=True)
    index = {}
    panel = price_panel()

    # filters
    filters = {"data": {"cmdt_data": [{"cmdt_id": cid, "cmdt_name": ag} for _, cid, ag, _ in COMMODITIES]}}
    write_json(OUT / "agmarknet_filters.json", filters)
    index[CFG["sources"]["agmarknet_filters"]] = "agmarknet_filters.json"

    months = []
    y, m = RUN_YEAR, RUN_MONTH
    for _ in range(8):
        months.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months = sorted(months)

    for label, cid, ag, item in COMMODITIES:
        d = DESIGN[label]
        for y, m in months:
            pm_y, pm = (y, m - 1) if m > 1 else (y - 1, 12)
            k_now = f"prices_{MONTHS[m-1]}_{y}"
            k_prev = f"prices_{MONTHS[pm-1]}_{pm_y}"
            k_ly = f"prices_{MONTHS[m-1]}_{y-1}"
            rows = []
            sub = panel[(panel.label == label) & (panel.year == y) & (panel.month == m)]
            for st in sub.state:
                now = panel[(panel.label == label) & (panel.state == st) & (panel.year == y) & (panel.month == m)].price
                prev = panel[(panel.label == label) & (panel.state == st) & (panel.year == pm_y) & (panel.month == pm)].price
                ly = panel[(panel.label == label) & (panel.state == st) & (panel.year == y - 1) & (panel.month == m)].price
                now_v = float(now.iloc[0]) if len(now) else None
                prev_v = float(prev.iloc[0]) if len(prev) else None
                ly_v = None if d.get("no_ly") else (float(ly.iloc[0]) if len(ly) else None)
                mom = ((now_v / prev_v) - 1) * 100 if now_v and prev_v else None
                yoy = ((now_v / ly_v) - 1) * 100 if now_v and ly_v else None
                rows.append({
                    "state": st, k_now: now_v, k_prev: prev_v, k_ly: ly_v,
                    "change_over_previous_month": mom, "change_over_previous_year": yoy,
                })
            avg = {
                k_now: float(sub.price.mean()) if len(sub) else None,
                k_prev: float(panel[(panel.label == label) & (panel.year == pm_y) & (panel.month == pm)].price.mean() or 0) or None,
                k_ly: None if d.get("no_ly") else float(panel[(panel.label == label) & (panel.year == y - 1) & (panel.month == m)].price.mean() or 0) or None,
            }
            payload = {"success": True, "rows": rows, "average": avg}
            rel = f"agmarknet/{cid}_{y}_{m:02d}.json"
            write_json(OUT / rel, payload)
            params = {"report_mode": "Statewise", "commodity": cid, "year": y, "month": m}
            index[FixtureStore.key(CFG["sources"]["agmarknet_monthly"], params)] = rel

    # CPI basket
    items = [(f"01.1.{i:02d}", c[3]) for i, c in enumerate(COMMODITIES, 1)]
    # latest month discovery
    disc = {"data": [{"month": MONTHS[CPI_MONTH - 1].title(), "year": str(CPI_YEAR), "item": "Rice",
                      "code": items[9][0], "sector": "Combined", "index": 110.0, "inflation": 5.0}]}
    # actually Rice is index 9 in COMMODITIES (0-based)
    rice_code = next(code for code, name in items if name == "Rice")
    disc = {"data": [{"month": "November", "year": "2026", "item": "Rice", "code": rice_code,
                      "sector": "Combined", "index": 110.2, "inflation": 5.1}]}
    write_json(OUT / "cpi_latest_2026.json", disc)
    index[FixtureStore.key(CFG["sources"]["mospi_cpi"], {"base_year": 2024, "series": "Current", "state_code": 1, "limit": 100, "year": 2026, "item_code": 1})] = "cpi_latest_2026.json"
    write_json(OUT / "cpi_latest_2025.json", {"data": []})
    index[FixtureStore.key(CFG["sources"]["mospi_cpi"], {"base_year": 2024, "series": "Current", "state_code": 1, "limit": 100, "year": 2025, "item_code": 1})] = "cpi_latest_2025.json"

    basket_rows = []
    for code, name in items:
        basket_rows.append({"item": name, "code": code, "sector": "Combined", "month": "November", "year": "2026", "index": 110, "inflation": 4})
    # headline rows
    basket_rows += [
        {"group": "CPI (General)", "code": None, "sector": "Combined", "month": "November", "year": "2026", "index": 110.43, "inflation": 6.17},
        {"division": "Food and beverages", "code": "01", "sector": "Combined", "month": "November", "year": "2026", "index": 113.44, "inflation": 8.64},
        {"division": "Food", "code": "01.1", "sector": "Combined", "month": "November", "year": "2026", "index": 113.89, "inflation": 9.04},
    ]
    write_json(OUT / "cpi_basket.json", {"data": basket_rows, "meta_data": {"totalPages": 1}})
    index[FixtureStore.key(CFG["sources"]["mospi_cpi"], {"base_year": 2024, "series": "Current", "state_code": 1, "limit": 100, "year": 2026, "month_code": 11, "page": 1})] = "cpi_basket.json"

    ordered = sorted(items)
    name_to_n = {name: i + 1 for i, (_, name) in enumerate(ordered)}
    for label, cid, ag, item in COMMODITIES:
        n = name_to_n[item]
        for yy in (2025, 2026):
            data = []
            last_m = 12 if yy == 2025 else CPI_MONTH
            for m in range(1, last_m + 1):
                t = (yy - 2019) * 12 + m
                idx = 100 + 0.15 * t + (0.4 if label != "Wheat atta" else 0.1)
                infl = 3.0 + 0.8 * math.sin(t / 5) + (0.3 if DESIGN[label].get("mom") and DESIGN[label]["mom"] > 0 else -0.2)
                for sector in ("Combined", "Rural", "Urban"):
                    data.append({"item": item, "code": next(c for c, nm in items if nm == item),
                                 "year": str(yy), "month": MONTHS[m - 1].title(), "sector": sector,
                                 "index": round(idx, 2), "inflation": round(infl, 2)})
            rel = f"cpi/{n}_{yy}.json"
            write_json(OUT / rel, {"data": data, "meta_data": {"totalPages": 1}})
            index[FixtureStore.key(CFG["sources"]["mospi_cpi"], {"base_year": 2024, "series": "Current", "state_code": 1, "limit": 100, "year": yy, "item_code": n})] = rel

    # weights xlsx summing to 100
    wb = Workbook()
    ws = wb.active
    ws.title = "5.3d"
    ws.append(["Annexure"])
    ws.append(["CPI 2024 weights"])
    ws.append([])
    ws.append(["Item Code", "Item Name", "Share in All India"])
    tracked = sum(WEIGHTS.values())
    for i, (name, w) in enumerate(WEIGHTS.items(), 1):
        ws.append([f"W{i:02d}", name, w])
    ws.append(["REST", "All other items", round(100.0 - tracked, 4)])
    xlsx = OUT / "Annex_5.3.xlsx"
    wb.save(xlsx)
    index[CFG["sources"]["cpi_weights_xlsx"]] = "Annex_5.3.xlsx"

    # rainfall 1991-2025
    series = {}
    for y in range(1991, 2026):
        for m in range(1, 13):
            base = [12, 18, 22, 30, 45, 140, 220, 200, 150, 60, 20, 12][m - 1]
            series[f"{y}-{m:02d}"] = round(base * (1.05 if y == 2025 and m in (6, 7, 8, 9) else 1.0), 2)
    coll = CFG["sources"]["cckp_collection"].format(end=2025)
    url = f"{CFG['sources']['cckp_base']}{coll}/IND"
    write_json(OUT / "cckp_2025.json", {"data": {"IND": series}})
    index[FixtureStore.key(url, {"_format": "json"})] = "cckp_2025.json"

    # data.gov.in
    key = CFG["sources"]["datagovin_sample_key"]
    for label, cid, ag, item in COMMODITIES:
        payload = {"total": 40, "updated_date": "2026-12-21",
                   "records": [{"commodity": ag, "arrival_date": "21/12/2026", "market": "Pune"}]}
        rel = f"dgi/{cid}.json"
        write_json(OUT / rel, payload)
        params = {"api-key": key, "format": "json", "limit": 10, "filters[commodity]": ag}
        index[FixtureStore.key(CFG["sources"]["datagovin_resource"], params)] = rel

    # history national + CPI panel
    hist = OUT / "history"
    hist.mkdir(exist_ok=True)
    nat_rows = []
    for label, cid, ag, item in COMMODITIES:
        d = DESIGN[label]
        for y, m in ym_iter(201902, 202611):
            pm_y, pm = (y, m - 1) if m > 1 else (y - 1, 12)
            now = panel[(panel.label == label) & (panel.year == y) & (panel.month == m)]
            prev = panel[(panel.label == label) & (panel.year == pm_y) & (panel.month == pm)]
            ly = panel[(panel.label == label) & (panel.year == y - 1) & (panel.month == m)]
            if now.empty:
                continue
            price = float(now.price.mean())
            pprev = float(prev.price.mean()) if len(prev) else None
            ply = None if d.get("no_ly") else (float(ly.price.mean()) if len(ly) else None)
            mom = ((price / pprev) - 1) * 100 if pprev else None
            yoy = ((price / ply) - 1) * 100 if ply else None
            n = int(now.state.nunique())
            nat_rows.append({
                "label": label, "year": y, "month": m, "price": round(price, 3),
                "price_prev_month": None if pprev is None else round(pprev, 3),
                "price_prev_year": None if ply is None else round(ply, 3),
                "mandi_mom_pct": None if mom is None else round(mom, 3),
                "mandi_yoy_pct": None if yoy is None else round(yoy, 3),
                "n_states_mom": n if pprev else 0, "n_states_yoy": 0 if ply is None else n,
                "ym": y * 100 + m,
            })
    pd.DataFrame(nat_rows).to_csv(hist / "mandi_history_national.csv", index=False)

    cpi_rows = []
    for label, cid, ag, item in COMMODITIES:
        prev_idx = None
        for y, m in ym_iter(201902, 202611):
            t = (y - 2019) * 12 + m
            # correlate CPI MoM with a lagged mandi-like seasonal
            mom = 0.25 * math.sin(t / 4) + 0.05 * math.cos(t / 7)
            idx = 100.0 if prev_idx is None else prev_idx * (1 + mom / 100)
            yoy = 4.0 + mom
            cpi_rows.append({"ym": y * 100 + m, "commodity": label, "idx24": round(idx, 4),
                             "off_yoy24": round(yoy, 3), "mom24": round(mom, 3), "yoy24": round(yoy, 3),
                             "cpi_mom": round(mom, 3), "cpi_yoy": round(yoy, 3)})
            prev_idx = idx
    pd.DataFrame(cpi_rows).to_csv(hist / "cpi_panel_spliced.csv", index=False)
    pd.DataFrame({"as_of": [202012, 202106, 202212, 202306, 202412, 202506, 202609],
                  "outcome_month": [202101, 202107, 202301, 202307, 202501, 202507, 202610]}).to_csv(
        hist / "trailing_oos_panel.csv", index=False)

    (OUT / "index.json").write_text(json.dumps(index, indent=1, sort_keys=True))
    print(f"wrote {len(index)} fixture keys to {OUT}")


if __name__ == "__main__":
    main()
