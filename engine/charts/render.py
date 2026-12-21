"""Shared chart export helpers. Product charts call these for consistent PNG output."""
from __future__ import annotations

from pathlib import Path

from PIL import Image


def flatten_rgb(path: Path) -> Path:
    path = Path(path)
    Image.open(path).convert("RGB").save(path)
    return path


def save_matplotlib_png(fig, path: Path, dpi: int = 160) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi, bbox_inches="tight", pad_inches=0.28, facecolor="white")
    return flatten_rgb(path)


def save_plotly_png(fig, path: Path, width: int = 1400, height: int = 800, scale: int = 2) -> Path | None:
    """Best-effort Plotly PNG export. Returns None if kaleido/orca is unavailable."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fig.write_image(str(path), width=width, height=height, scale=scale)
        return flatten_rgb(path)
    except Exception:
        return None
