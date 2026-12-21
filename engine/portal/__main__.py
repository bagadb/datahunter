"""Build the static report portal.

    python -m engine.portal --output site/
"""
from __future__ import annotations

import argparse
from pathlib import Path

from engine.paths import ROOT
from engine.portal.build import build_portal


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default="site", help="Directory for the static site")
    ap.add_argument("--workdir", default=None, help="Repo or run directory that contains output/")
    ap.add_argument("--cname", default="datahunter.shreyasl.work", help="Custom domain written to site/CNAME")
    args = ap.parse_args(argv)
    workdir = Path(args.workdir).resolve() if args.workdir else ROOT
    out = Path(args.output)
    if not out.is_absolute():
        out = (workdir / out).resolve()
    build_portal(workdir, out, cname=args.cname)
    print(f"Portal: {out / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
