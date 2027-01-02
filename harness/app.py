"""Flask app for the local Data Hunter Harness."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from engine.paths import ROOT
from engine.product import list_products, load_config
from harness.clock import iso, now_ist
from harness.config_store import ensure_defaults, load_product_config, save_product_config, source_catalog
from harness.db import HarnessDB
from harness.llm_health import llm_status
from harness.publisher import PublishError, approve_run, gate_publish, publish_run, reject_run
from harness.runner import active_runs, commentary_sections, freshness_rows, run_product
from harness.scheduler import Scheduler, next_slot
from harness import progress

STATIC = Path(__file__).resolve().parent / "static"


def _db_path(workdir: Path) -> Path:
    return workdir / "data" / "harness" / "harness.sqlite"


def _summary(run: dict | None) -> dict:
    if not run or not run.get("summary_json"):
        return {}
    try:
        return json.loads(run["summary_json"])
    except json.JSONDecodeError:
        return {}


def _run_payload(run: dict | None) -> dict | None:
    if not run:
        return None
    summary = _summary(run)
    return {
        **{k: run.get(k) for k in (
            "id", "product", "run_date", "trigger", "status", "started_at", "finished_at",
            "elapsed_s", "error", "approval_status", "approved_by", "reviewed_at", "reject_reason", "log_path",
        )},
        "headline": summary.get("catchy_headline"),
        "layman_summary": summary.get("layman_summary"),
        "commentary_source": summary.get("commentary_source"),
        "commentary_sections": commentary_sections(summary),
        "freshness": freshness_rows(summary),
        "validation": summary.get("validation") or {},
        "generation_status": summary.get("generation_status"),
        "offline": summary.get("offline_fixtures"),
        "publish_gate": gate_publish(run),
        "telemetry": summary.get("telemetry") or {},
        "freshness_raw": summary.get("freshness") or {},
        "git_sha": summary.get("git_sha"),
    }


def create_app(workdir: str | Path | None = None, start_scheduler: bool = True) -> Flask:
    root = Path(workdir).resolve() if workdir else ROOT
    db = HarnessDB(_db_path(root))
    ensure_defaults(db)
    started_at = now_ist()
    db.set("harness_started_at", iso(started_at))

    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["HARNESS_DB"] = db
    app.config["WORKDIR"] = root

    def schedule_run(product: str, trigger: str) -> int:
        return run_product(db, product, trigger=trigger, workdir=root)

    scheduler = Scheduler(db, started_at=started_at, runner=schedule_run)
    app.config["SCHEDULER"] = scheduler

    if start_scheduler:
        def loop() -> None:
            while True:
                try:
                    scheduler.tick()
                except Exception as exc:  # noqa: BLE001
                    db.set("scheduler_error", str(exc))
                time.sleep(20)

        threading.Thread(target=loop, daemon=True, name="harness-scheduler").start()

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/catalogue")
    def catalogue():
        return send_from_directory(STATIC, "catalogue.html")

    @app.get("/lab")
    def lab():
        return send_from_directory(STATIC, "index.html")

    @app.get("/api/status")
    def api_status():
        products = []
        llm = None
        for product in list_products():
            cfg = load_product_config(db, product)
            if llm is None:
                llm = llm_status(cfg)
            latest = db.latest_run(product)
            nxt = next_slot(now_ist(), cfg.get("schedule_time") or "07:00", bool(cfg.get("schedule_enabled", True)))
            last_skip = next((e for e in db.list_schedule_events(product, 8) if e["outcome"] == "skipped"), None)
            products.append({
                "id": product,
                "name": cfg.get("name"),
                "short_name": cfg.get("short_name"),
                "config": cfg,
                "sources": source_catalog(product),
                "latest": _run_payload(latest),
                "next_run_at": nxt.isoformat() if nxt else None,
                "last_skip": last_skip,
                "last_publish": db.latest_publish(product),
                "running_id": active_runs().get(product),
            })
        return jsonify({
            "now": iso(),
            "started_at": db.get("harness_started_at"),
            "heartbeat": db.get("last_heartbeat"),
            "llm": llm,
            "last_publish": db.latest_publish(),
            "publishes": db.list_publishes(limit=20),
            "schedule_events": db.list_schedule_events(limit=20),
            "pages_url": "https://datahunter.shreyasl.work",
            "products": products,
            "placeholders": {
                "lab": "Lab is next: pick sources, write an open prompt, then normalize, backtest, and draft.",
                "catalogue": "Catalogue stays available as the browser you already use. Manual sync and source quick-test land later.",
            },
        })

    @app.get("/api/reports/<product>")
    def api_report(product: str):
        if product not in list_products():
            return jsonify({"error": "Unknown report"}), 404
        cfg = load_product_config(db, product)
        runs = [_run_payload(r) for r in db.list_runs(product, 40)]
        nxt = next_slot(now_ist(), cfg.get("schedule_time") or "07:00", bool(cfg.get("schedule_enabled", True)))
        return jsonify({
            "id": product,
            "meta": load_config(product),
            "config": cfg,
            "sources": source_catalog(product),
            "runs": runs,
            "events": db.list_schedule_events(product, 20),
            "next_run_at": nxt.isoformat() if nxt else None,
            "last_publish": db.latest_publish(product),
            "publishes": db.list_publishes(product, 20),
            "llm": llm_status(cfg),
            "running_id": active_runs().get(product),
        })

    @app.put("/api/reports/<product>/config")
    def api_save_config(product: str):
        if product not in list_products():
            return jsonify({"error": "Unknown report"}), 404
        saved = save_product_config(db, product, request.get_json(force=True) or {})
        return jsonify({"ok": True, "config": saved, "saved_at": iso(), "why": "Configuration saved on this PC."})

    @app.post("/api/reports/<product>/run")
    def api_run(product: str):
        if product not in list_products():
            return jsonify({"error": "Unknown report"}), 404
        body = request.get_json(silent=True) or {}
        try:
            run_id = run_product(
                db, product, trigger="manual", run_date=body.get("date"), workdir=root
            )
        except RuntimeError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 409
        return jsonify({"ok": True, "run_id": run_id, "why": "Run started on this PC."})

    @app.get("/api/runs/<int:run_id>")
    def api_run_detail(run_id: int):
        run = db.get_run(run_id)
        if not run:
            return jsonify({"error": "Run not found"}), 404
        log_text = ""
        if run.get("log_path") and Path(run["log_path"]).exists():
            log_text = Path(run["log_path"]).read_text(encoding="utf-8", errors="replace")
        payload = _run_payload(run)
        payload["log"] = log_text
        payload["progress"] = progress.snapshot(run_id)
        return jsonify(payload)

    @app.get("/api/runs/<int:run_id>/progress")
    def api_progress(run_id: int):
        snap = progress.snapshot(run_id) or {"run_id": run_id, "done": True, "message": "No live progress. Open the run for the saved log."}
        run = db.get_run(run_id)
        if run:
            snap["status"] = run.get("status")
        return jsonify(snap)

    @app.get("/api/runs/<int:run_id>/events")
    def api_events(run_id: int):
        def stream():
            while True:
                snap = progress.snapshot(run_id) or {}
                run = db.get_run(run_id) or {}
                payload = {**snap, "status": run.get("status"), "approval_status": run.get("approval_status")}
                yield f"data: {json.dumps(payload)}\n\n"
                if snap.get("done") or run.get("status") not in {None, "running", "queued"}:
                    break
                time.sleep(0.6)

        return Response(stream(), mimetype="text/event-stream")

    @app.post("/api/runs/<int:run_id>/approve")
    def api_approve(run_id: int):
        try:
            run = approve_run(db, run_id, approved_by="harness")
        except PublishError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "run": _run_payload(run), "why": "Approved. Publish now is unlocked."})

    @app.post("/api/runs/<int:run_id>/reject")
    def api_reject(run_id: int):
        body = request.get_json(silent=True) or {}
        try:
            run = reject_run(db, run_id, body.get("reason") or "")
        except PublishError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "run": _run_payload(run), "why": run.get("reject_reason")})

    @app.post("/api/runs/<int:run_id>/publish")
    def api_publish(run_id: int):
        body = request.get_json(silent=True) or {}
        try:
            result = publish_run(db, run_id, workdir=root, dry_run=bool(body.get("dry_run")))
        except PublishError as exc:
            return jsonify({"ok": False, "error": str(exc), "url": "https://datahunter.shreyasl.work"}), 400
        return jsonify(result)

    @app.get("/preview/<product>/<run_date>/")
    @app.get("/preview/<product>/<run_date>/<path:filename>")
    def preview(product: str, run_date: str, filename: str = "report.html"):
        folder = root / "output" / product / run_date
        if not folder.exists():
            return jsonify({"error": "No rendered report for that date yet."}), 404
        return send_from_directory(folder, filename)

    return app
