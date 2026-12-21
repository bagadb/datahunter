"""Daily publish helper with a human approval gate.

Runs both products, builds the static portal, then opens or updates a dated
GitHub pull request instead of pushing straight to master.

    python -m engine.publish
    python -m engine.publish --date 2026-12-21 --offline-fixtures
    python -m engine.publish --stamp-approved --approved-by master-merge
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from engine.approval import APPROVED, approved_fields, pending_fields
from engine.llm.adapter import commentary_source_label
from engine.paths import ROOT
from engine.portal.build import build_portal

PRODUCTS = ("food_intelligence", "trade_intelligence")
FIXTURES = {
    "food_intelligence": ROOT / "tests" / "fixtures" / "food_intelligence",
    "trade_intelligence": ROOT / "tests" / "fixtures" / "trade_intelligence",
}
IST = timezone(timedelta(hours=5, minutes=30))


def kolkata_today() -> str:
    return datetime.now(IST).date().isoformat()


def _run(cmd: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, check=check, text=True, capture_output=True)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n")


def summary_paths(workdir: Path, product: str, run_date: str) -> list[Path]:
    base = workdir / "output" / product
    return [
        base / run_date / "run_summary.json",
        base / "latest" / "run_summary.json",
        base / run_date / "csv_pack" / "run_summary.json",
        base / "latest" / "csv_pack" / "run_summary.json",
    ]


def latest_run_date(workdir: Path) -> str | None:
    dates = []
    for product in PRODUCTS:
        latest = _read_json(workdir / "output" / product / "latest" / "run_summary.json")
        if latest.get("run_date"):
            dates.append(str(latest["run_date"]))
    return max(dates) if dates else None


def stamp_approval(workdir: Path, run_date: str, fields: dict) -> None:
    for product in PRODUCTS:
        paths = summary_paths(workdir, product, run_date)
        latest = _read_json(workdir / "output" / product / "latest" / "run_summary.json")
        latest_date = latest.get("run_date")
        if latest_date and latest_date != run_date:
            paths.extend(summary_paths(workdir, product, str(latest_date)))
        seen = set()
        for path in paths:
            if path in seen or not path.exists():
                continue
            seen.add(path)
            payload = _read_json(path)
            payload.update(fields)
            _write_json(path, payload)


def freshness_summary(summary: dict) -> str:
    rows = summary.get("freshness") or {}
    if not rows:
        return "n/a"
    bits = []
    for source, row in rows.items():
        stamp = row.get("last_updated") or "n/a"
        if row.get("fallback") or row.get("fetch_status") == "fallback_fixture":
            state = "fallback/stale"
        elif row.get("ok"):
            state = "ok"
        else:
            state = "degraded"
        bits.append(f"{source} {stamp} ({state})")
    return "; ".join(bits)


def validation_summary(summary: dict) -> str:
    validation = summary.get("validation") or {}
    status = summary.get("generation_status") or "n/a"
    checks = validation.get("n_checks", "n/a")
    failed = validation.get("n_failed", "n/a")
    return f"{status}; {checks} checks, {failed} failed"


def build_pr_body(workdir: Path, run_date: str) -> str:
    lines = [
        f"## Daily report review · {run_date}",
        "",
        "Human approval gate: merge this pull request only after reading each brief.",
        "Nothing goes live on `datahunter.shreyasl.work` until this lands on `master`.",
        "",
    ]
    for product in PRODUCTS:
        summary = _read_json(workdir / "output" / product / run_date / "run_summary.json")
        title = product.replace("_", " ")
        lines += [
            f"### {title}",
            "",
            f"**Catchy headline:** {summary.get('catchy_headline') or 'n/a'}",
            "",
            f"**Layman summary:** {summary.get('layman_summary') or 'n/a'}",
            "",
            f"**Validation:** {validation_summary(summary)}",
            "",
            f"**Freshness:** {freshness_summary(summary)}",
            "",
            f"**Approval status:** {summary.get('approval_status') or 'pending_review'}",
            "",
            f"**Commentary source:** {summary.get('commentary_source') or 'n/a'}",
            "",
        ]
        ingestion = summary.get("ingestion") or {}
        fallbacks = ingestion.get("fallbacks") or []
        if fallbacks:
            lines += [
                f"**Live fallback:** {len(fallbacks)} request(s) used a bundled fixture or cached snapshot after a live timeout or failure. Those sources are marked stale.",
                "",
            ]
    lines += [
        "Python computed every metric. Commentary is grounded in those metrics or a deterministic fallback.",
        "Missing values stay n/a. A failed live fetch is never recorded as a successful live pull.",
        "",
        "To publish: review the briefs, then merge this pull request into `master`.",
        "The portal workflow stamps `approved` and deploys GitHub Pages at `datahunter.shreyasl.work`.",
        "",
    ]
    return "\n".join(lines)


def _product_commentary_label(summary: dict) -> str:
    source = summary.get("commentary_source")
    if source:
        return commentary_source_label(str(source), summary.get("commentary_detail"))
    return "n/a"


def run_products(workdir: Path, run_date: str, offline: bool) -> None:
    python = sys.executable
    failures: list[str] = []
    for product in PRODUCTS:
        cmd = [
            python, "-m", "engine.run",
            "--product", product,
            "--mode", "both",
            "--date", run_date,
            "--workdir", str(workdir),
        ]
        if offline:
            cmd += ["--offline-fixtures", str(FIXTURES[product])]
        proc = subprocess.run(cmd, cwd=ROOT, text=True)
        summary = _read_json(workdir / "output" / product / run_date / "run_summary.json")
        label = _product_commentary_label(summary)
        status = summary.get("generation_status") or f"exit_{proc.returncode}"
        print(f"{product} commentary_source: {label}", flush=True)
        print(f"{product} generation_status: {status}", flush=True)
        if proc.returncode != 0:
            failures.append(f"{product} run failed with status {proc.returncode}")
    if failures:
        raise SystemExit("product runs failed: " + "; ".join(failures))
    stamp_approval(workdir, run_date, pending_fields())
    index = build_portal(workdir, workdir / "site", cname="datahunter.shreyasl.work")
    if not index.exists() or not (workdir / "site" / "bts" / "evidence.json").exists():
        raise SystemExit("portal sanity check failed: site/index.html or site/bts/evidence.json missing")


def _git(workdir: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return _run(["git", *args], cwd=workdir, check=check)


def _ensure_git_identity(workdir: Path) -> None:
    name = _git(workdir, ["config", "user.name"], check=False)
    email = _git(workdir, ["config", "user.email"], check=False)
    if not (name.stdout or "").strip():
        _git(workdir, ["config", "user.name", "github-actions[bot]"])
    if not (email.stdout or "").strip():
        _git(workdir, ["config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])


def _output_paths(run_date: str) -> list[str]:
    paths = []
    for product in PRODUCTS:
        paths.append(f"output/{product}/{run_date}")
        paths.append(f"output/{product}/latest")
    return paths


def _existing_pr_number(workdir: Path, branch: str) -> str | None:
    listed = _run(
        ["gh", "pr", "list", "--head", branch, "--base", "master", "--state", "open", "--json", "number"],
        cwd=workdir,
        check=False,
    )
    if listed.returncode != 0 or not (listed.stdout or "").strip():
        return None
    try:
        rows = json.loads(listed.stdout)
    except json.JSONDecodeError:
        return None
    if rows:
        return str(rows[0].get("number"))
    return None


def open_review_pr(workdir: Path, run_date: str, dry_run: bool = False) -> str:
    branch = f"reports/{run_date}"
    body = build_pr_body(workdir, run_date)
    body_path = workdir / "output" / f"pr_body_{run_date}.md"
    body_path.parent.mkdir(parents=True, exist_ok=True)
    body_path.write_text(body)
    if dry_run:
        return body

    _ensure_git_identity(workdir)
    _git(workdir, ["checkout", "-B", branch])
    _git(workdir, ["add", "-f", *_output_paths(run_date)])
    status = _git(workdir, ["status", "--porcelain"], check=False)
    if status.stdout.strip():
        _git(workdir, ["commit", "-m", f"Daily reports for {run_date} pending review"])
    _git(workdir, ["fetch", "origin", branch], check=False)
    pushed = _git(workdir, ["push", "-u", "origin", branch, "--force-with-lease"], check=False)
    if pushed.returncode != 0:
        _git(workdir, ["push", "-u", "origin", branch])

    title = f"Daily reports {run_date}: review before publish"
    existing = _existing_pr_number(workdir, branch)
    if existing:
        edited = _run(
            ["gh", "pr", "edit", existing, "--title", title, "--body", body],
            cwd=workdir,
            check=False,
        )
        if edited.returncode == 0:
            view = _run(["gh", "pr", "view", existing, "--json", "url", "-q", ".url"], cwd=workdir, check=False)
            return (view.stdout or "").strip() or f"updated PR #{existing}"
        raise SystemExit("Could not update the existing review pull request.\n" + (edited.stderr or edited.stdout or ""))

    gh = _run(
        ["gh", "pr", "create", "--base", "master", "--head", branch, "--title", title, "--body", body],
        cwd=workdir,
        check=False,
    )
    if gh.returncode == 0:
        return (gh.stdout or "").strip() or body

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY", "bagadb/datahunter")
    if not token:
        raise SystemExit(
            "Could not open a pull request with gh, and GITHUB_TOKEN is unset.\n"
            + (gh.stderr or gh.stdout or "")
        )
    import requests

    response = requests.post(
        f"https://api.github.com/repos/{repo}/pulls",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
        json={"title": title, "head": branch, "base": "master", "body": body},
        timeout=(10, 20),
    )
    if response.status_code == 422:
        listed = requests.get(
            f"https://api.github.com/repos/{repo}/pulls",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            params={"head": f"{repo.split('/')[0]}:{branch}", "base": "master", "state": "open"},
            timeout=(10, 20),
        )
        listed.raise_for_status()
        rows = listed.json() or []
        if rows:
            number = rows[0]["number"]
            patched = requests.patch(
                f"https://api.github.com/repos/{repo}/pulls/{number}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
                json={"title": title, "body": body},
                timeout=(10, 20),
            )
            patched.raise_for_status()
            return patched.json().get("html_url") or body
    response.raise_for_status()
    return response.json().get("html_url") or body


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", dest="run_date", default=None, help="Run date YYYY-MM-DD (default: today in Asia/Kolkata)")
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--offline-fixtures", action="store_true", help="Use recorded fixtures instead of live APIs")
    ap.add_argument("--dry-run", action="store_true", help="Build reports and print the PR body without git/GitHub")
    ap.add_argument("--skip-run", action="store_true", help="Reuse existing outputs and only open the review PR")
    ap.add_argument("--stamp-approved", action="store_true", help="Mark existing manifests approved")
    ap.add_argument("--approved-by", default="master-merge")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    workdir = Path(args.workdir).resolve() if args.workdir else ROOT
    run_date = args.run_date or latest_run_date(workdir) or kolkata_today()

    if args.stamp_approved:
        stamp_approval(
            workdir,
            run_date,
            approved_fields(args.approved_by, datetime.now(timezone.utc).replace(microsecond=0).isoformat()),
        )
        print(f"Stamped {APPROVED} for {run_date}")
        return 0

    if not args.run_date:
        run_date = kolkata_today()

    if not args.skip_run:
        run_products(workdir, run_date, offline=args.offline_fixtures)
    else:
        stamp_approval(workdir, run_date, pending_fields())
        index = build_portal(workdir, workdir / "site", cname="datahunter.shreyasl.work")
        if not index.exists():
            raise SystemExit("portal sanity check failed")

    result = open_review_pr(workdir, run_date, dry_run=args.dry_run)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
