#!/usr/bin/env python3
"""Re-run food_intelligence verification against an existing output directory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from products.food_intelligence.verify import run_checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--workdir", default=".")
    args = ap.parse_args()
    out = Path(args.output)
    ctx = SimpleNamespace(output_dir=out, workdir=Path(args.workdir), config=__import__("yaml").safe_load(
        Path("products/food_intelligence/config.yaml").read_text()), mode="both")
    results = run_checks(ctx, {})
    failed = [r for r in results if not r.ok]
    print(f"{len(results)} checks, {len(failed)} failed")
    for r in failed:
        print("FAIL", r.name, r.detail)
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
