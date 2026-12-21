"""Static chart fallbacks for the Port Pulse brief."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from engine.charts.render import save_matplotlib_png

NAVY = "#0F1C2E"
COLORS = {"CONGESTED": "#B42318", "ELEVATED": "#B45309", "NORMAL": "#1F7A4D", "n/a": "#9CA3AF"}


def make_charts(out_dir: Path, table: pd.DataFrame) -> None:
    out_dir = Path(out_dir)
    labels = list(table["port"])
    cargo = [None if pd.isna(v) else float(v) for v in table["cargo_t"]]
    anch = [None if pd.isna(v) else float(v) for v in table["anchorage"]]
    colors = [COLORS.get(s, "#9CA3AF") for s in table["status"]]

    fig, ax = plt.subplots(figsize=(8.4, 4.2))
    vals = [0 if v is None else v for v in cargo]
    ax.barh(labels[::-1], vals[::-1], color=colors[::-1], height=0.62)
    ax.set_xlabel("Cargo handled, tonnes")
    ax.set_title("How much cargo each port handled", loc="left", color=NAVY, fontsize=12)
    ax.grid(axis="x", color="#eee")
    xmax = max(vals) if vals else 1
    ax.set_xlim(0, xmax * 1.22 if xmax else 1)
    for i, v in enumerate(cargo[::-1]):
        ax.text((0 if v is None else v) + xmax * 0.015, i, "n/a" if v is None else f"{v:,.0f}", va="center", fontsize=8, color="#333")
    fig.tight_layout()
    save_matplotlib_png(fig, out_dir / "cargo_throughput.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8.4, 4.2))
    vals = [0 if v is None else v for v in anch]
    ax.barh(labels[::-1], vals[::-1], color=colors[::-1], height=0.62)
    ax.set_xlabel("Ships waiting")
    ax.set_title("How many ships are waiting outside each port", loc="left", color=NAVY, fontsize=12)
    ax.grid(axis="x", color="#eee")
    xmax = max(vals) if vals else 1
    ax.set_xlim(0, max(xmax * 1.28, 1))
    for i, v in enumerate(anch[::-1]):
        ax.text((0 if v is None else v) + max(xmax, 1) * 0.03, i, "n/a" if v is None else f"{v:.0f}", va="center", fontsize=8, color="#333")
    fig.tight_layout()
    save_matplotlib_png(fig, out_dir / "anchorage_queue.png")
    plt.close(fig)
