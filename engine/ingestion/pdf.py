"""PDF text extraction and daily snapshot archiving.

Ports overwrite the same daily filenames. Every downloaded PDF is therefore
copied into the run-date snapshot folder under a stable archive name before
any text is extracted.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path


class PdfExtractError(RuntimeError):
    pass


def is_pdf(content: bytes) -> bool:
    return content[:4] == b"%PDF"


def archive_pdf(content: bytes, archive_dir: Path, archive_name: str) -> Path:
    """Write raw PDF bytes into the dated snapshot archive. Never overwrite a different file silently."""
    archive_dir = Path(archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / archive_name
    if path.exists():
        existing = path.read_bytes()
        if existing != content:
            digest = hashlib.sha1(content).hexdigest()[:8]
            stem = path.stem
            path = archive_dir / f"{stem}_{digest}{path.suffix or '.pdf'}"
    path.write_bytes(content)
    return path


def extract_text(pdf_path: Path, layout: bool = True) -> str:
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise PdfExtractError(f"PDF missing: {pdf_path}")
    cmd = ["pdftotext"]
    if layout:
        cmd.append("-layout")
    cmd.extend([str(pdf_path), "-"])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise PdfExtractError("pdftotext is required (install poppler-utils)") from exc
    if proc.returncode != 0:
        raise PdfExtractError(proc.stderr.strip() or f"pdftotext failed for {pdf_path}")
    return proc.stdout


def extract_text_from_bytes(content: bytes, archive_dir: Path, archive_name: str) -> tuple[Path, str]:
    if not is_pdf(content):
        raise PdfExtractError(f"{archive_name} is not a PDF")
    path = archive_pdf(content, archive_dir, archive_name)
    return path, extract_text(path)


def copy_pdf(src: Path, dest: Path) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return dest
