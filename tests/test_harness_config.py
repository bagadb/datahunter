from harness.config_store import default_config, load_product_config, save_product_config
from harness.db import HarnessDB


def test_config_defaults_and_round_trip(tmp_path):
    db = HarnessDB(tmp_path / "harness.sqlite")
    cfg = load_product_config(db, "food_intelligence")
    assert cfg["llm_provider"] == "lmstudio"
    assert cfg["llm_model"] == "gemma-4-12b-it-uncensored-heretic"
    assert cfg["sources"]["agmarknet"] is True
    saved = save_product_config(db, "food_intelligence", {
        "sources": {"agmarknet": False, "cckp": False},
        "schedule_time": "08:15",
        "auto_publish": True,
        "llm_model": "gemma-4-12b-it-uncensored-heretic",
        "offline": True,
    })
    assert saved["sources"]["agmarknet"] is False
    assert saved["sources"]["mospi_cpi"] is True
    assert saved["schedule_time"] == "08:15"
    assert saved["auto_publish"] is True
    again = load_product_config(db, "food_intelligence")
    assert again["offline"] is True
    assert again["sources"]["cckp"] is False
    db.close()


def test_trade_defaults_include_port_sources():
    cfg = default_config("trade_intelligence")
    assert cfg["sources"]["paradip"] is True
    assert cfg["sources"]["grid_india"] is True
    assert cfg["schedule_time"] == "07:00"
    assert cfg["auto_publish"] is False
