"""Number formatting that never prints negative zero and shows exact zero without a sign."""
import pandas as pd


def sgn(x, d=1, plus=True):
    """Signed number, rounded FIRST so -0.009 at 1dp reads '0.0', never '-0.0'."""
    if x is None or pd.isna(x):
        return "n/a"
    r = round(float(x), d)
    if r == 0:
        return f"{0:.{d}f}"
    return f"{r:+.{d}f}" if plus else f"{r:.{d}f}"


def nstates(n):
    """'1 state', '2 states', '0 states'."""
    n = int(n)
    return f"{n} state" if n == 1 else f"{n} states"


def na(x, d=1, sign=False, suf=""):
    if x is None or pd.isna(x):
        return "n/a"
    return (sgn(x, d) if sign else f"{round(float(x), d) + 0.0:.{d}f}") + suf
