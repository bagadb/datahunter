"""Discover and load a product plugin from products/<name>/.

Adding product #2 only requires a new folder with config.yaml, sources.py,
analysis.py and report.py that implement the contract below.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from engine.paths import product_dir


class SourcesModule(Protocol):
    def fetch_all(self, ctx: Any) -> dict: ...


class AnalysisModule(Protocol):
    def run(self, ctx: Any, fetched: dict) -> dict: ...


class ReportModule(Protocol):
    def build(self, ctx: Any, analysis: dict, mode: str) -> None: ...


@dataclass
class Product:
    name: str
    root: Path
    config: dict
    sources: Any
    analysis: Any
    report: Any


def list_products() -> list[str]:
    from engine.paths import PRODUCTS_DIR

    if not PRODUCTS_DIR.exists():
        return []
    names = []
    for p in sorted(PRODUCTS_DIR.iterdir()):
        if p.is_dir() and (p / "config.yaml").exists():
            names.append(p.name)
    return names


def load_config(name: str) -> dict:
    path = product_dir(name) / "config.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Unknown product '{name}': missing {path}")
    with path.open() as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg.setdefault("id", name)
    return cfg


def load_product(name: str) -> Product:
    root = product_dir(name)
    if not root.exists():
        raise FileNotFoundError(f"Unknown product '{name}': {root} does not exist")
    cfg = load_config(name)
    pkg = f"products.{name}"
    sources = importlib.import_module(f"{pkg}.sources")
    analysis = importlib.import_module(f"{pkg}.analysis")
    report = importlib.import_module(f"{pkg}.report")
    for mod, attr in ((sources, "fetch_all"), (analysis, "run"), (report, "build")):
        if not hasattr(mod, attr):
            raise AttributeError(f"{mod.__name__} must define {attr}()")
    return Product(name=name, root=root, config=cfg, sources=sources, analysis=analysis, report=report)
