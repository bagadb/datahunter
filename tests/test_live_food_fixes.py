import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from engine.llm.adapter import commentary_source_label
from engine.publish import run_products
from products.food_intelligence import history
from products.food_intelligence.sources import PACE_MAX_S, PACE_MIN_S, commodities_from_config, pace_live_source
from products.food_intelligence.verify import pressure_formula_max_diff, pressure_formula_ok

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "food_intelligence"


def test_live_mode_seeds_baseline_on_empty_data_and_passes_min_24(tmp_path):
    work = tmp_path / "live_empty"
    hist = history.history_dir(work)
    assert not hist.exists()
    meta = history.ensure_history_store(hist, fixtures=None, min_months=history.MIN_PAIRS)
    assert meta["seeded"] is True
    assert meta["history_baseline"] == "bundled_historical_baseline"
    assert meta["months_before_seed"] < 24
    assert meta["months_after_seed"] >= 24

    nat_h, cpi_h = history.load_store(hist)
    cfg = yaml.safe_load((ROOT / "products" / "food_intelligence" / "config.yaml").read_text())
    commodities = commodities_from_config(cfg)
    weights = pd.DataFrame(
        [{"cpi_item": cpi_item, "cpi_weight_pct": 1.0} for _, _, _, cpi_item in commodities]
    )
    as_of = 202611
    closed_max = int(nat_h.ym.max())
    sig = history.replay_signals(nat_h, weights, closed_max, commodities)
    tm = history.trailing_metrics(sig, nat_h, cpi_h, as_of, commodities)
    scored = tm[tm.trail_n_k0.notna()]
    assert len(scored)
    assert (scored.trail_n_k0 >= 24).all()
    assert (tm.trail_hit_n_k0.dropna() >= 24).all()


def test_live_overlay_wins_for_recent_months(tmp_path):
    hist = history.history_dir(tmp_path)
    history.ensure_history_store(hist, fixtures=None)
    nat_h, cpi_h = history.load_store(hist)
    baseline_price = float(nat_h[(nat_h.label == "Onion") & (nat_h.ym == 202611)].price.iloc[0])
    live_price = baseline_price + 12.5
    nat_live = pd.DataFrame([{
        "label": "Onion",
        "year": 2026,
        "month": 11,
        "price": live_price,
        "price_prev_month": 2100.0,
        "price_prev_year": 1200.0,
        "mandi_mom_pct": 1.0,
        "mandi_yoy_pct": 10.0,
        "n_states_mom": 12,
        "n_states_yoy": 12,
        "ym": 202611,
    }])
    nat_h, _ = history.update_store(hist, nat_h, cpi_h, nat_live, pd.DataFrame(), 202612)
    stored = float(nat_h[(nat_h.label == "Onion") & (nat_h.ym == 202611)].price.iloc[0])
    assert stored == live_price
    assert stored != baseline_price
    assert history.history_month_count(*history.load_store(hist)) >= 24


def test_onion_like_rounding_formula_uses_unrounded_values():
    weight, mom, acc = 0.700563, -17.229, -73.454
    score = weight * (0.5 * mom + 0.5 * acc)
    raw = pd.DataFrame([{
        "commodity": "Onion",
        "cpi_weight_pct": weight,
        "mandi_mom_pct": mom,
        "yoy_accel_pp": acc,
        "pressure_score": score,
    }])
    rounded = raw.round(3)
    rounded_diff = pressure_formula_max_diff(rounded)
    assert rounded_diff == pytest.approx(0.0194, abs=0.0001)
    assert rounded_diff > 0.01

    ok, diff = pressure_formula_ok(raw, atol=0.01)
    assert ok
    assert diff == pytest.approx(0.0, abs=1e-12)

    precise = raw.round(6)
    ok6, diff6 = pressure_formula_ok(precise, atol=0.01)
    assert ok6
    assert diff6 < 0.01


def test_commentary_source_labels():
    assert commentary_source_label("llm", model="kaggle-llm") == "llm (kaggle-llm)"
    assert commentary_source_label("fallback", "LLM endpoint unset") == "fallback: LLM endpoint unset"
    assert commentary_source_label("llm (kaggle-llm)") == "llm (kaggle-llm)"


def test_engine_run_prints_commentary_source(tmp_path):
    proc = subprocess.run(
        [
            sys.executable, "-m", "engine.run",
            "--product", "food_intelligence",
            "--mode", "both",
            "--date", "2026-12-21",
            "--offline-fixtures", str(FIXTURES),
            "--workdir", str(tmp_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    blob = proc.stdout + proc.stderr
    assert proc.returncode == 0, blob
    assert "Commentary source:" in blob
    assert ("llm (" in blob) or ("fallback:" in blob)
    summary = json.loads((tmp_path / "output" / "food_intelligence" / "2026-12-21" / "run_summary.json").read_text())
    assert summary["commentary_source"].startswith(("llm (", "fallback:"))
    history_meta = summary.get("history") or {}
    assert history_meta.get("months_after_overlay", 0) >= 24
    freshness = (summary.get("freshness") or {}).get("food_history") or {}
    assert freshness.get("live_overlay") is True
    assert freshness.get("history_baseline")


def test_publish_runs_all_products_before_failing(monkeypatch, tmp_path, capsys):
    calls = []

    def fake_run(cmd, cwd, text=True):
        product = cmd[cmd.index("--product") + 1]
        calls.append(product)
        out = tmp_path / "output" / product / "2026-12-21"
        out.mkdir(parents=True, exist_ok=True)
        (out / "run_summary.json").write_text(json.dumps({
            "commentary_source": "fallback: LLM endpoint unset",
            "generation_status": "validation_failed" if product == "food_intelligence" else "ok",
        }))

        class Result:
            returncode = 2 if product == "food_intelligence" else 0

        return Result()

    monkeypatch.setattr("engine.publish.subprocess.run", fake_run)
    with pytest.raises(SystemExit, match="food_intelligence run failed"):
        run_products(tmp_path, "2026-12-21", offline=True)
    assert calls == ["food_intelligence", "trade_intelligence"]
    printed = capsys.readouterr().out
    assert "food_intelligence commentary_source: fallback: LLM endpoint unset" in printed
    assert "trade_intelligence commentary_source: fallback: LLM endpoint unset" in printed
    assert "trade_intelligence generation_status: ok" in printed


def test_live_source_pacing_jitters(monkeypatch):
    sleeps = []
    monkeypatch.setattr("products.food_intelligence.sources.time.sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr("products.food_intelligence.sources.random.uniform", lambda a, b: 0.37)

    class LiveHttp:
        fixtures = None

    class OfflineHttp:
        fixtures = object()

    delay = pace_live_source(LiveHttp())
    assert PACE_MIN_S <= 0.37 <= PACE_MAX_S
    assert delay == pytest.approx(0.37)
    assert pace_live_source(OfflineHttp()) == 0.0
    assert sleeps == [0.37]
