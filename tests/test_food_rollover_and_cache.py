from datetime import date
from pathlib import Path

from products.food_intelligence.fmt import nstates
from products.food_intelligence.sources import _month_needs_live_fetch, fetch_agmarknet
from products.food_intelligence.verify import run_checks


def test_nstates_handles_missing_and_plural():
    assert nstates(1) == "1 state"
    assert nstates(2) == "2 states"
    assert nstates(0) == "0 states"
    assert "nan" not in nstates(float("nan"))


def test_closed_agmarknet_months_do_not_need_live_fetch():
    run = date(2027, 1, 2)
    assert _month_needs_live_fetch(2027, 1, run) is True
    assert _month_needs_live_fetch(2026, 12, run) is True
    assert _month_needs_live_fetch(2026, 11, run) is False
    assert _month_needs_live_fetch(2026, 5, run) is False


def test_agmarknet_uses_closed_month_cache(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "23_2026_05.json").write_text(
        '{"rows": [{"state": "MH", "price": 10, "price_prev_month": 9, "price_prev_year": 8, "mom_pct": 1, "yoy_pct": 2}], "average": {"price": 10, "price_prev_month": 9, "price_prev_year": 8}}'
    )

    class BoomHttp:
        fixtures = None

        def get_json(self, *a, **k):
            raise AssertionError("closed month should not hit the live API")

    status = {}
    nat, states = fetch_agmarknet(
        BoomHttp(),
        {"sources": {"agmarknet_monthly": "https://example.invalid"}},
        [("Onion", 23, "Onion", "Onion")],
        [(2026, 5)],
        status,
        workers=1,
        polite=False,
        cache_dir=cache,
        run_date=date(2027, 1, 2),
    )
    assert status["agmarknet"]["cache_hits"] == 1
    assert status["agmarknet"]["live_calls"] == 0
    assert float(nat.iloc[0]["price"]) == 10
    assert len(states) == 1
