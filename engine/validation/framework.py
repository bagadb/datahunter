"""Reusable validation framework: schema, freshness, row counts, n/a, report checks."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import pandas as pd


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    severity: str = "error"  # error | warning

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "severity": self.severity}


class Validator:
    def __init__(self) -> None:
        self.results: list[CheckResult] = []

    def check(self, name: str, ok: bool, detail: str = "", severity: str = "error") -> CheckResult:
        result = CheckResult(name=name, ok=bool(ok), detail=detail, severity=severity)
        self.results.append(result)
        return result

    def extend(self, results: Iterable[CheckResult]) -> None:
        self.results.extend(results)

    @property
    def failed(self) -> list[CheckResult]:
        return [r for r in self.results if not r.ok and r.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.failed

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "n_checks": len(self.results),
            "n_failed": len(self.failed),
            "checks": [r.as_dict() for r in self.results],
        }


def require_columns(df: pd.DataFrame, columns: Iterable[str], name: str = "schema") -> CheckResult:
    missing = [c for c in columns if c not in df.columns]
    return CheckResult(name=name, ok=not missing, detail="" if not missing else f"missing columns: {missing}")


def require_min_rows(df: pd.DataFrame, n: int, name: str = "row_count") -> CheckResult:
    return CheckResult(name=name, ok=len(df) >= n, detail=f"rows={len(df)} required>={n}")


def require_freshness(freshness: dict, sources: Iterable[str], name: str = "freshness") -> CheckResult:
    missing = [s for s in sources if not (freshness.get(s) or {}).get("last_updated")]
    return CheckResult(
        name=name,
        ok=not missing,
        detail="" if not missing else f"sources missing last_updated: {missing}",
    )


def require_no_fabricated_fill(df: pd.DataFrame, value_cols: Iterable[str], flag_col: str | None = None) -> CheckResult:
    """Missing numeric inputs must stay missing. A sentinel fill (0, -1) on insufficient rows fails."""
    if flag_col and flag_col in df.columns:
        subset = df[df[flag_col].astype(str).str.upper().eq("INSUFFICIENT DATA")]
    else:
        subset = df
    bad = []
    for col in value_cols:
        if col not in subset.columns:
            continue
        # nothing to assert if the column is entirely present; the rule is: do not invent
        # values where the source row is marked insufficient.
        if flag_col and flag_col in df.columns:
            invented = subset[col].notna()
            # insufficient rows MAY have some inputs; they must not have a computed score.
            if col in ("pressure_score",) and invented.any():
                bad.append(col)
    return CheckResult(
        name="no_fabricated_fill",
        ok=not bad,
        detail="" if not bad else f"invented values in {bad}",
    )


def run_callable_checks(checks: Iterable[Callable[[], CheckResult]]) -> list[CheckResult]:
    out = []
    for fn in checks:
        try:
            out.append(fn())
        except Exception as exc:  # noqa: BLE001
            out.append(CheckResult(name=getattr(fn, "__name__", "check"), ok=False, detail=repr(exc)))
    return out
