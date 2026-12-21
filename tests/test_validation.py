import pandas as pd

from engine.validation.framework import Validator, require_columns, require_min_rows, require_no_fabricated_fill


def test_schema_and_counts():
    df = pd.DataFrame({"commodity": ["Onion"], "signal": ["WATCH"], "pressure_score": [1.2]})
    v = Validator()
    v.extend([
        require_columns(df, ["commodity", "signal", "pressure_score"], "schema"),
        require_min_rows(df, 1, "rows"),
        require_no_fabricated_fill(df, ["pressure_score"], "signal"),
    ])
    assert v.ok


def test_insufficient_score_must_stay_missing():
    df = pd.DataFrame({
        "commodity": ["Wheat atta"],
        "signal": ["INSUFFICIENT DATA"],
        "pressure_score": [0.0],
    })
    result = require_no_fabricated_fill(df, ["pressure_score"], "signal")
    assert not result.ok
