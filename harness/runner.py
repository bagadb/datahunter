"""Run a product through engine.run and capture logs, summaries, and progress."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from engine.approval import pending_fields
from engine.paths import ROOT
from engine.product import list_products
from harness.clock import iso
from harness.config_store import load_product_config
from harness.db import HarnessDB
from harness import progress

FIXTURES = {
    "food_intelligence": ROOT / "tests" / "fixtures" / "food_intelligence",
    "trade_intelligence": ROOT / "tests" / "fixtures" / "trade_intelligence",
}

_RUN_LOCK = threading.Lock()
_ACTIVE: dict[str, int] = {}


def commentary_sections(summary: dict[str, Any] | None) -> list[dict[str, str]]:
    detail = str((summary or {}).get("commentary_detail") or "")
    rows = []
    for part in detail.split(";"):
        bit = part.strip()
        if "=" not in bit:
            continue
        name, value = bit.split("=", 1)
        name = name.strip()
        value = value.strip()
        writer = "llm" if value == "llm" or value.startswith("llm") else "fallback"
        rows.append({"section": name, "writer": writer, "detail": value})
    if not rows:
        source = str((summary or {}).get("commentary_source") or "")
        writer = "llm" if source.startswith("llm") else "fallback"
        rows.append({"section": "all", "writer": writer, "detail": source or "n/a"})
    return rows


def freshness_rows(summary: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows = []
    for source, row in ((summary or {}).get("freshness") or {}).items():
        if not isinstance(row, dict):
            continue
        if row.get("skipped") or row.get("fetch_status") == "disabled":
            state = "off"
        elif row.get("fallback") or row.get("fetch_status") == "fallback_fixture" or row.get("stale"):
            state = "fallback" if row.get("fallback") or row.get("fetch_status") == "fallback_fixture" else "stale"
        elif row.get("ok"):
            state = "live"
        else:
            state = "stale"
        rows.append({
            "source": source,
            "state": state,
            "last_updated": row.get("last_updated") or "n/a",
            "fetched_at": row.get("fetched_at"),
            "ok": bool(row.get("ok")),
            "why": row.get("live_error") or row.get("error") or row.get("fetch_status") or state,
        })
    return rows


def _stage_from_line(line: str) -> tuple[str, str, int] | None:
    text = line.strip()
    mapping = [
        ("Agmarknet", "fetch", "Pulling Agmarknet mandi prices", 18),
        ("MoSPI CPI", "fetch", "Pulling MoSPI CPI", 32),
        ("World Bank", "fetch", "Pulling rainfall context", 40),
        ("data.gov.in", "fetch", "Checking data.gov.in freshness", 46),
        ("Commentary source:", "commentary", "Writing grounded commentary", 72),
        ("Outputs:", "validate", "Validating report outputs", 88),
        ("Status:", "validate", text, 94),
    ]
    for needle, stage, message, pct in mapping:
        if needle in text:
            return stage, message, pct
    if "History store seeded" in text:
        return "analysis", "Seeding historical baseline", 52
    return None


def _apply_llm_env(cfg: dict[str, Any]) -> dict[str, str]:
    env = os.environ.copy()
    env["DATAHUNTER_HTTP_PROFILE"] = "local"
    env["DATAHUNTER_LLM_PROVIDER"] = str(cfg.get("llm_provider") or "lmstudio")
    env["DATAHUNTER_LLM_BASE_URL"] = str(cfg.get("llm_base_url") or "http://localhost:1234/v1")
    env["DATAHUNTER_LLM_MODEL"] = str(cfg.get("llm_model") or "gemma-4-12b-it-uncensored-heretic")
    env.setdefault("DATAHUNTER_LLM_API_KEY", env.get("DATAHUNTER_LLM_API_KEY") or "lm-studio")
    if cfg.get("llm_fallback_enabled", True):
        env["DATAHUNTER_LLM_FALLBACK_BASE_URL"] = str(cfg.get("llm_fallback_base_url") or "https://api.groq.com/openai/v1")
        env["DATAHUNTER_LLM_FALLBACK_MODEL"] = str(cfg.get("llm_fallback_model") or "openai/gpt-oss-120b")
        groq = env.get("GROQ_API_KEY") or env.get("DATAHUNTER_LLM_FALLBACK_API_KEY")
        if groq:
            env["DATAHUNTER_LLM_FALLBACK_API_KEY"] = groq
    env["DATAHUNTER_ENABLED_SOURCES"] = json.dumps(cfg.get("sources") or {})
    return env


def workdir_for(root: Path | None = None) -> Path:
    return Path(root) if root else ROOT


def run_product(
    db: HarnessDB,
    product: str,
    *,
    trigger: str = "manual",
    run_date: str | None = None,
    workdir: Path | None = None,
    python: str | None = None,
) -> int:
    if product not in list_products():
        raise ValueError(f"Unknown product {product}")
    with _RUN_LOCK:
        if product in _ACTIVE:
            raise RuntimeError(f"{product} is already running (run {_ACTIVE[product]}).")
        cfg = load_product_config(db, product)
        date = run_date or iso()[:10]
        run_id = db.insert_run(product, date, trigger)
        _ACTIVE[product] = run_id
    thread = threading.Thread(
        target=_execute,
        args=(db, run_id, product, date, cfg, workdir_for(workdir), python or sys.executable),
        daemon=True,
    )
    thread.start()
    return run_id


def run_product_blocking(
    db: HarnessDB,
    product: str,
    *,
    trigger: str = "manual",
    run_date: str | None = None,
    workdir: Path | None = None,
    python: str | None = None,
) -> int:
    run_id = run_product(db, product, trigger=trigger, run_date=run_date, workdir=workdir, python=python)
    while True:
        row = db.get_run(run_id)
        if row and row["status"] not in {"running", "queued"}:
            return run_id
        time.sleep(0.2)


def _execute(
    db: HarnessDB,
    run_id: int,
    product: str,
    run_date: str,
    cfg: dict[str, Any],
    workdir: Path,
    python: str,
) -> None:
    log_dir = workdir / "data" / "harness" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{product}_{run_date}_{run_id}.log"
    progress.start(run_id, product, f"Starting {product} for {run_date}")
    db.update_run(run_id, log_path=str(log_path), status="running")
    cmd = [
        python, "-m", "engine.run",
        "--product", product,
        "--mode", str(cfg.get("mode") or "both"),
        "--date", run_date,
        "--workdir", str(workdir),
        "--enabled-sources", json.dumps(cfg.get("sources") or {}),
    ]
    if cfg.get("offline"):
        cmd += ["--offline-fixtures", str(FIXTURES[product])]
    env = _apply_llm_env(cfg)
    t0 = time.time()
    lines: list[str] = []
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        with log_path.open("w", encoding="utf-8") as fh:
            for line in proc.stdout:
                fh.write(line)
                fh.flush()
                lines.append(line.rstrip())
                stage = _stage_from_line(line)
                if stage:
                    progress.update(run_id, stage=stage[0], message=stage[1], pct=stage[2], line=line.rstrip())
                else:
                    progress.update(
                        run_id,
                        stage="running",
                        message=line.strip() or "Working",
                        pct=min(90, 10 + len(lines)),
                        line=line.rstrip(),
                    )
        code = proc.wait()
        summary_path = workdir / "output" / product / run_date / "run_summary.json"
        summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
        summary.update(pending_fields())
        if summary_path.exists():
            summary_path.write_text(json.dumps(summary, indent=2, default=str) + "\n")
        status = "ok" if code == 0 else ("validation_failed" if code == 2 else "error")
        db.update_run(
            run_id,
            status=status,
            finished_at=iso(),
            elapsed_s=round(time.time() - t0, 1),
            summary_json=json.dumps(summary, default=str),
            error=None if code == 0 else (summary.get("error") or f"exit {code}"),
            approval_status="pending_review",
        )
        progress.finish(
            run_id,
            status=status,
            message="Run finished and is waiting for review." if status == "ok" else f"Run ended with status {status}.",
        )
        if status == "ok" and cfg.get("auto_publish"):
            from harness.publisher import approve_run, publish_run

            approve_run(db, run_id, approved_by="auto-publish")
            publish_run(db, run_id, workdir=workdir)
    except Exception as exc:  # noqa: BLE001
        db.update_run(
            run_id,
            status="error",
            finished_at=iso(),
            elapsed_s=round(time.time() - t0, 1),
            error=repr(exc),
        )
        progress.finish(run_id, status="error", message=str(exc))
        log_path.write_text("\n".join(lines + [repr(exc)]), encoding="utf-8")
    finally:
        with _RUN_LOCK:
            if _ACTIVE.get(product) == run_id:
                _ACTIVE.pop(product, None)


def active_runs() -> dict[str, int]:
    with _RUN_LOCK:
        return dict(_ACTIVE)
