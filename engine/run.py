"""CLI entry point for the Data Hunter Report Factory.

    python -m engine.run --product food_intelligence [--mode client|personal|both]
                         [--date YYYY-MM-DD] [--offline-fixtures <dir>]
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

from engine import CODE_VERSION
from engine.alerts.notify import notify_failure, notify_run
from engine.analytics.helpers import json_safe
from engine.approval import pending_fields
from engine.context import RunContext
from engine.ingestion.cache import SnapshotCache
from engine.ingestion.fallback import annotate_freshness, fallback_fixture_dir
from engine.ingestion.freshness import FreshnessTracker
from engine.ingestion.http import FixtureStore, HttpClient
from engine.llm.adapter import commentary_source_label
from engine.paths import DEFAULT_DB, ROOT, run_output_dir, snapshot_dir
from engine.product import list_products, load_product
from engine.storage.r2 import R2Sync
from engine.storage.sqlite import Store
from engine.validation.framework import Validator

log = logging.getLogger("engine.run")


def git_sha(cwd: Path) -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=cwd, text=True).strip()
    except Exception:
        return "unknown"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--product", required=True, help="Product id under products/")
    ap.add_argument("--mode", choices=["client", "personal", "both"], default="both")
    ap.add_argument("--date", dest="run_date", default=None, help="Run date YYYY-MM-DD (default: today)")
    ap.add_argument("--offline-fixtures", default=None, help="Directory of recorded API fixtures")
    ap.add_argument("--workdir", default=None, help="Working directory for outputs, cache, and SQLite")
    ap.add_argument("--db", default=None, help="SQLite path (default: <workdir>/data/report_factory.sqlite)")
    ap.add_argument("--list-products", action="store_true")
    ap.add_argument("--enabled-sources", default=None, help="JSON object of source_id -> bool")
    return ap.parse_args(argv)


def _modes(mode: str) -> list[str]:
    return ["client", "personal"] if mode == "both" else [mode]


def _enabled_sources(raw: str | None) -> dict | None:
    import json
    import os

    blob = raw or os.environ.get("DATAHUNTER_ENABLED_SOURCES")
    if not blob:
        return None
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    if args.list_products:
        print("\n".join(list_products()))
        return 0

    workdir = Path(args.workdir).resolve() if args.workdir else ROOT
    run_date = date.fromisoformat(args.run_date) if args.run_date else date.today()
    product = load_product(args.product)
    out = run_output_dir(args.product, run_date.isoformat(), workdir)
    cache = snapshot_dir(args.product, run_date.isoformat(), workdir)
    out.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)

    db_path = Path(args.db) if args.db else (workdir / "data" / "report_factory.sqlite")
    r2 = R2Sync()
    r2.restore_sqlite(db_path)
    store = Store(db_path)

    fixtures = FixtureStore(Path(args.offline_fixtures)) if args.offline_fixtures else None
    fallback = None
    if fixtures is None:
        fixture_dir = fallback_fixture_dir(args.product)
        if (fixture_dir / "index.json").exists():
            fallback = FixtureStore(fixture_dir)
    http = HttpClient(cache=SnapshotCache(cache), fixtures=fixtures, fallback_fixtures=fallback)
    ctx = RunContext(
        product=args.product,
        config=product.config,
        run_date=run_date,
        mode=args.mode,
        workdir=workdir,
        output_dir=out,
        snapshot_dir=cache,
        http=http,
        store=store,
        freshness=FreshnessTracker(),
        offline_fixtures=Path(args.offline_fixtures) if args.offline_fixtures else None,
        enabled_sources=_enabled_sources(args.enabled_sources),
    )

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.time()
    sha = git_sha(ROOT)
    status = "ok"
    summary: dict = {}
    try:
        from engine.llm.adapter import llm_call_log, llm_elapsed_s, reset_llm_calls

        reset_llm_calls()
        stages: dict[str, float] = {}
        t_fetch = time.time()
        fetched = product.sources.fetch_all(ctx)
        stages["fetch_s"] = round(time.time() - t_fetch, 3)
        ingestion = annotate_freshness(ctx.freshness, http)
        t_compute = time.time()
        analysis = product.analysis.run(ctx, fetched)
        stages["compute_s"] = round(time.time() - t_compute, 3)
        validator = Validator()
        t_validate = time.time()
        if hasattr(product.analysis, "validate"):
            validator.extend(product.analysis.validate(ctx, analysis))
        stages["validate_s"] = round(time.time() - t_validate, 3)
        t_render = time.time()
        for mode in _modes(args.mode):
            product.report.build(ctx, analysis, mode)
        render_total = time.time() - t_render
        llm_s = llm_elapsed_s()
        stages["llm_s"] = llm_s
        stages["render_s"] = round(max(render_total - llm_s, 0.0), 3)
        t_verify = time.time()
        if hasattr(product.report, "verify"):
            validator.extend(product.report.verify(ctx, analysis))
        stages["validate_s"] = round(stages["validate_s"] + (time.time() - t_verify), 3)
        analysis_summary = analysis.get("summary") or {}
        narrative = ctx.extras.get("narrative") or {}
        commentary = ctx.extras.get("commentary")
        commentary_detail = narrative.get("detail") or (commentary.detail if commentary else None)
        commentary_label = commentary_source_label(
            narrative.get("source") or (commentary.source if commentary else None),
            commentary_detail,
        )
        print(f"Commentary source: {commentary_label}", flush=True)
        summary = {
            **analysis_summary,
            "run_date": run_date.isoformat(),
            "product": args.product,
            "mode": args.mode,
            "elapsed_s": round(time.time() - t0, 1),
            "started_at": started,
            "finished_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "git_sha": sha,
            "code_version": CODE_VERSION,
            "engine_version": CODE_VERSION,
            "generation_status": "ok" if validator.ok else "validation_failed",
            "offline_fixtures": bool(args.offline_fixtures),
            "freshness": ctx.freshness.as_dict(),
            "ingestion": ingestion,
            "validation": validator.as_dict(),
            "telemetry": {
                "stages": stages,
                "sources": ingestion.get("source_stats") or [],
                "llm_calls": llm_call_log(),
            },
            "storage": {"sqlite": str(db_path), "r2": r2.enabled},
            "commentary": narrative.get("text") or (commentary.text if commentary else None),
            "commentary_source": commentary_label,
            "commentary_detail": commentary_detail,
            "catchy_headline": narrative.get("catchy_headline") or (commentary.catchy_headline if commentary else None),
            "layman_summary": narrative.get("layman_summary") or (commentary.layman_summary if commentary else None),
            "report_copy": narrative.get("report_copy") or (commentary.report_copy if commentary else None),
            **pending_fields(),
        }
        (out / "run_summary.json").write_text(json.dumps(json_safe(summary), indent=2))
        (out / "validation.json").write_text(json.dumps(validator.as_dict(), indent=2))
        if not validator.ok:
            status = "validation_failed"
            log.error("validation failed: %s", [c.name for c in validator.failed])
        _persist(ctx, analysis, summary, started, status, sha)
        latest = workdir / "output" / args.product / "latest"
        if latest.exists():
            shutil.rmtree(latest)
        shutil.copytree(out, latest)
        r2.sync_run_artifacts(args.product, run_date.isoformat(), out, cache, db_path)
        notify_run(store, args.product, run_date.isoformat(), summary, failed=status != "ok")
        print(f"Outputs: {out}", flush=True)
        print(f"Status: {status}  checks={validator.as_dict()['n_checks']} failed={validator.as_dict()['n_failed']}", flush=True)
        return 0 if status == "ok" else 2
    except Exception as exc:  # noqa: BLE001
        status = "error"
        log.error("run failed: %s", exc)
        traceback.print_exc()
        summary = {
            "run_date": run_date.isoformat(),
            "product": args.product,
            "mode": args.mode,
            "generation_status": "error",
            "error": repr(exc),
            "git_sha": sha,
            "code_version": CODE_VERSION,
        }
        (out / "run_summary.json").write_text(json.dumps(json_safe(summary), indent=2))
        for mode in _modes(args.mode):
            store.upsert_run(
                args.product, run_date.isoformat(), mode,
                status=status, git_sha=sha, code_version=CODE_VERSION,
                started_at=started, finished_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                summary=summary,
            )
        notify_failure(store, args.product, run_date.isoformat(), repr(exc))
        return 1
    finally:
        store.close()


def _persist(ctx: RunContext, analysis: dict, summary: dict, started: str, status: str, sha: str) -> None:
    finished = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for mode in _modes(ctx.mode):
        ctx.store.upsert_run(
            ctx.product, ctx.run_id, mode,
            status=status, git_sha=sha, code_version=CODE_VERSION,
            started_at=started, finished_at=finished, summary=summary,
        )
    for source, row in ctx.freshness.as_dict().items():
        ctx.store.upsert_freshness(ctx.product, ctx.run_id, source, row)
    observations = analysis.get("observations") or []
    if observations:
        ctx.store.upsert_observations(observations)


if __name__ == "__main__":
    sys.exit(main())
