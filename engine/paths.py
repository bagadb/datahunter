"""Repository and run-directory helpers."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_DIR = ROOT / "products"
TEMPLATES_DIR = ROOT / "templates"
DATA_DIR = ROOT / "data"
DEFAULT_DB = DATA_DIR / "report_factory.sqlite"


def product_dir(name: str) -> Path:
    return PRODUCTS_DIR / name


def run_output_dir(product: str, run_date: str, workdir: Path | None = None) -> Path:
    base = Path(workdir) if workdir else ROOT
    return base / "output" / product / run_date


def snapshot_dir(product: str, run_date: str, workdir: Path | None = None) -> Path:
    base = Path(workdir) if workdir else ROOT
    return base / "data_cache" / product / run_date
