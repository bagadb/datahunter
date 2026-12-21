"""Shared deterministic helpers. The LLM never computes these values."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def to_numeric_or_na(value: Any) -> float:
    try:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return float("nan")
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def pct_change(new: Any, old: Any) -> float:
    a, b = to_numeric_or_na(new), to_numeric_or_na(old)
    if pd.isna(a) or pd.isna(b) or b == 0:
        return float("nan")
    return (a / b - 1.0) * 100.0


def json_safe(obj: Any) -> Any:
    """Convert NaN/NaT/numpy scalars so json.dumps produces valid JSON (null, never NaN)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        x = float(obj)
        return None if math.isnan(x) or math.isinf(x) else x
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return obj
