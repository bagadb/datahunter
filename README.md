# Data Hunter Free-Compute Report Factory

Config-driven Python reporting engine. Product #1 is the India Food-Inflation Early-Warning brief.

Source repository: [bagadb/datahunter](https://github.com/bagadb/datahunter). The published portal is `https://datahunter.shreyasl.work`.

Python computes every indicator. The optional LLM writes grounded commentary only. Missing values stay `n/a`. Raw API responses are snapshotted per run date.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo apt-get install -y poppler-utils   # pdftotext / pdfinfo / pdfimages for verification
```

## Run

```bash
# Live pull (2–5 min cold; faster with cache)
.venv/bin/python -m engine.run --product food_intelligence --mode both

# Modes: client | personal | both
.venv/bin/python -m engine.run --product food_intelligence --mode client --date 2026-12-21

# Offline fixture run (tests / CI without live APIs)
.venv/bin/python -m engine.run --product food_intelligence --mode both \
  --date 2026-12-21 --offline-fixtures tests/fixtures/food_intelligence

.venv/bin/python -m engine.run --product trade_intelligence --mode both \
  --date 2026-12-21 --offline-fixtures tests/fixtures/trade_intelligence

# Static portal (zero backend)
.venv/bin/python -m engine.portal --output site/
```

Outputs land in `output/<product>/<YYYY-MM-DD>/` and are copied to `output/<product>/latest/`:

| File | Mode | What it is |
|---|---|---|
| `food_inflation_report.pdf` | client | Commercial research note with sources-and-licences footer |
| `csv_pack/` | client | CSV pack for subscribers |
| `summary.md` | personal | Compact Markdown table + insights |
| `report.html` | personal | Interactive brief: jump nav, KPI strip, Plotly charts, searchable tables |
| `pressure_scores.csv` and companion CSVs | both | Deterministic analysis tables |
| `early_warning.png`, `score_drivers.png` | both | Chart images |
| `run_summary.json` | both | Freshness, git SHA, code version, validation, signals |

## Environment variables

| Variable | Purpose |
|---|---|
| `DATAGOVIN_API_KEY` | Optional personal data.gov.in key. Sample key is used if unset. |
| `DATAHUNTER_LLM_BASE_URL` | Optional hosted Kaggle OpenAI-compatible vLLM endpoint. Set this in GitHub repo Settings → Secrets and variables → Actions. |
| `DATAHUNTER_LLM_API_KEY` | Optional key for the hosted Kaggle endpoint. Same GitHub Actions secrets page. |
| `DATAHUNTER_LLM_MODEL` | Default `kaggle-llm` (serving `Qwen/Qwen3-8B-AWQ`). Optional GitHub Actions secret. |
| `LLM_API_KEY` | Legacy alias. If unset and no Kaggle URL is set, commentary falls back to a deterministic summary. |
| `LLM_BASE_URL` | Legacy alias. Default `https://api.openai.com/v1` |
| `LLM_MODEL` | Legacy alias. Default `gpt-4o-mini` |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Cloudflare R2 sync. If any is unset, storage stays local. |
| `R2_ENDPOINT` | Optional custom S3 endpoint |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` | Email alerts. No-op if unset. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram alerts. No-op if unset. |

## Tests

```bash
.venv/bin/python scripts/generate_food_fixtures.py   # refresh fixtures if needed
.venv/bin/python scripts/generate_trade_fixtures.py
.venv/bin/pytest
```

The fixture end-to-end test runs `python -m engine.run --product food_intelligence --mode both` and requires the original food-intelligence verification checks to pass.

## Add product #2

Create `products/trade_intelligence/` with:

```text
config.yaml    # metadata, sources, thresholds, report modes
sources.py     # def fetch_all(ctx) -> dict
analysis.py    # def run(ctx, fetched) -> dict   (+ optional validate)
report.py      # def build(ctx, analysis, mode)  (+ optional verify)
```

Then run:

```bash
python -m engine.run --product trade_intelligence --mode both
```

The engine discovers any folder under `products/` that contains `config.yaml`. Shared HTTP retry/backoff, snapshot caching, freshness tracking, SQLite upserts, R2 sync, LLM grounding, PDF theme, PDF snapshot archiving, and alerts stay in `engine/`.

## Port Pulse

`products/trade_intelligence/` reads the daily port PDFs, archives each raw file under the run date, and publishes cargo throughput, anchorage queues, berth occupancy, a port status of `CONGESTED`, `ELEVATED`, `NORMAL` or `n/a`, and the India Port Pulse index. A port or metric that cannot be read stays `n/a`.

## Static portal and Namecheap DNS

Build the portal after the product runs:

```bash
python -m engine.portal --output site/
```

`site/` is a static website: `index.html`, wrapped interactive briefs, client PDFs, CSV packs, and the evidence ledger at `/bts`. Host it on GitHub Pages or Cloudflare Pages. Keep `shreyasl.work` DNS at Namecheap. Do not change the domain nameservers.

In Namecheap, open Domain List → `shreyasl.work` → Advanced DNS → Add New Record.

GitHub Pages:

```text
Type: CNAME    Host: datahunter    Value: bagadb.github.io    TTL: Automatic
```

That single record publishes the portal at `https://datahunter.shreyasl.work`. In `bagadb/datahunter` → Settings → Pages, set the custom domain to `datahunter.shreyasl.work`. The portal build writes `site/CNAME` with that hostname. GitHub Pages for this repository is served from `bagadb.github.io`.

Cloudflare Pages alternative, still without moving nameservers:

```text
Type: CNAME    Host: datahunter    Value: <project>.pages.dev    TTL: Automatic
```

Use the `*.pages.dev` hostname Cloudflare shows for the project. The apex domain `shreyasl.work` stays on Namecheap DNS.

`.github/workflows/portal.yml` builds the static site and deploys it to GitHub Pages for `bagadb/datahunter`. On merge to `master` it stamps `approval_status: approved` and publishes pre-built outputs when they are present, otherwise it rebuilds from the offline fixtures.

## Data Hunter Harness (this PC)

The daily work now runs on your Windows desktop. GitHub Pages only hosts the published site.

One-command start:

```bat
start-harness.bat
```

or in PowerShell:

```powershell
.\start-harness.ps1
```

The script creates `.venv` if needed, installs dependencies, and binds the harness to `0.0.0.0:8787` so a phone on the same Wi-Fi can open it.

1. Install Python 3.11+ and Git. Keep this repository cloned on the PC that will publish.
2. Start LM Studio, load `gemma-4-12b-it-uncensored-heretic`, set context to 16K, GPU only, and start the local OpenAI-compatible server on port `1234`.
3. Optional: set `GROQ_API_KEY` if you want Groq (`openai/gpt-oss-120b`) as the fallback when LM Studio is down.
4. Run `start-harness.bat`.
5. On this PC open `http://127.0.0.1:8787`. On your phone open `http://<pc-wifi-ip>:8787`.

The Reports screen shows last run, next scheduled run, validation, freshness, who wrote each commentary section, logs, preview, Approve / Reject, and Publish now. Lab and Catalogue are in the bottom nav; Catalogue opens the existing 4,305-source browser. If the PC was off at 07:00 IST, that slot is recorded as skipped and is not caught up.

Publishing uses your local git credentials, commits the approved outputs, and pushes `master`. GitHub Pages then updates `https://datahunter.shreyasl.work`.

## Schedule

`.github/workflows/daily_reports.yml` no longer has a cron. `workflow_dispatch` remains for a manual cloud run if you ever need it. The harness scheduler is the daily runner.

Live HTTP fetches use a 10s connect timeout, a 20s read timeout, and at most one retry. If a live source fails or times out, the run falls back to the bundled fixture or cached snapshot for that source and records the failure, fallback, and stale freshness in `run_summary.json` and `/bts/`. A failed live fetch is never marked as a successful live pull.

On a fresh runner, Food Intelligence seeds `data/food_intelligence/history/` from the real historical baseline in `baselines/food_intelligence/` when fewer than 24 months are stored, then overlays the live closed months so recent live data wins. Trade Intelligence seeds `data/trade_intelligence/history/` from `baselines/trade_intelligence/port_daily.csv` and appends each new daily snapshot. Both products write a walk-forward backtest on every run. Commentary is written as four compact LLM calls per product (headline/layer 1, layer 2/chart captions, layer 3 track record, layer 4 today's metrics). Each prompt stays well under the hosted 8B context window. A failed or invalid section falls back on its own; `commentary_detail` records the per-section status. `engine.run` and `engine.publish` print `commentary_source` (`llm (kaggle-llm)` or `fallback: <reason>`). `engine.publish` runs every configured product before failing, and never opens a review pull request from unvalidated output.

Optional Kaggle LLM secrets belong in GitHub repo **Settings → Secrets and variables → Actions**:

- `DATAHUNTER_LLM_BASE_URL`
- `DATAHUNTER_LLM_API_KEY`
- `DATAHUNTER_LLM_MODEL` (default `kaggle-llm`)

If those secrets are unset or the endpoint is unreachable, commentary falls back to deterministic grounded layman summaries and catchy headlines. Also enable **Settings → Actions → General → Workflow permissions → Read and write permissions**, and allow GitHub Actions to create pull requests, so the built-in token can open the review PR.

## Invariants

1. The LLM never calculates metrics.
2. Raw source snapshots are saved per date.
3. Re-running the same product and date upserts SQLite rows and does not duplicate alerts.
4. Every source records a last-updated timestamp.
5. Validation runs before a successful publish. Missing values are `n/a`.
6. Every report records run date, freshness, git SHA, code version, and generation status.
7. `--mode client` writes the commercial PDF and CSV pack. `--mode personal` writes Markdown, HTML, and exploratory outputs. `--mode both` writes all of them.
8. The LLM never invents numbers. Every report carries a grounded `catchy_headline` and `layman_summary`.
9. Fresh runs start as `pending_review`. Publishing to the live portal waits for Approve in the harness, unless auto-publish is turned on for that report.
