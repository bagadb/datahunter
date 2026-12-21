"""Display helpers. Missing values render as n/a, never as zero."""
from __future__ import annotations

import math

import pandas as pd


def is_missing(x) -> bool:
    if x is None:
        return True
    if isinstance(x, str) and x.strip().lower() in {"", "n/a", "nan", "none"}:
        return True
    try:
        return bool(pd.isna(x))
    except Exception:
        return False


def na(x, d=1, sign=False, suf="") -> str:
    if is_missing(x):
        return "n/a"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if math.isnan(v):
        return "n/a"
    txt = f"{v:+.{d}f}" if sign else f"{v:.{d}f}"
    return txt + suf


def num(x, d=0) -> str:
    if is_missing(x):
        return "n/a"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if d == 0:
        return f"{v:,.0f}"
    return f"{v:,.{d}f}"
