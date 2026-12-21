from engine.storage.sqlite import Store


def test_observation_upsert_is_idempotent(tmp_path):
    db = Store(tmp_path / "t.sqlite")
    row = dict(product="food_intelligence", obs_date="2026-12-21", source="analysis",
               entity="Onion", metric="pressure_score", value=1.2, value_text="1.2",
               unit="score", fetched_at="t1")
    db.upsert_observations([row])
    db.upsert_observations([{**row, "value": 1.5, "fetched_at": "t2"}])
    assert db.count_observations("food_intelligence", "2026-12-21") == 1
    db.close()


def test_run_upsert_does_not_duplicate(tmp_path):
    db = Store(tmp_path / "t.sqlite")
    db.upsert_run("food_intelligence", "2026-12-21", "both", status="ok", git_sha="a", code_version="0.1.0",
                  started_at="s", finished_at="f", summary={"n": 1})
    db.upsert_run("food_intelligence", "2026-12-21", "both", status="ok", git_sha="b", code_version="0.1.0",
                  started_at="s", finished_at="f2", summary={"n": 2})
    assert db.count_runs("food_intelligence", "2026-12-21") == 1
    assert db.get_run("food_intelligence", "2026-12-21", "both")["git_sha"] == "b"
    db.close()


def test_alert_record_is_idempotent(tmp_path):
    db = Store(tmp_path / "t.sqlite")
    assert db.record_alert("food_intelligence", "2026-12-21", "success:x", "email", "p", "t", "skipped")
    assert not db.record_alert("food_intelligence", "2026-12-21", "success:x", "email", "p", "t2", "skipped")
    db.close()
