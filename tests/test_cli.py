from engine.run import parse_args


def test_cli_flags():
    args = parse_args(["--product", "food_intelligence", "--mode", "both", "--date", "2026-12-21",
                       "--offline-fixtures", "tests/fixtures/food_intelligence"])
    assert args.product == "food_intelligence"
    assert args.mode == "both"
    assert args.run_date == "2026-12-21"
    assert args.offline_fixtures.endswith("food_intelligence")
