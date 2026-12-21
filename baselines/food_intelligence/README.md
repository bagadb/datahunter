# Food Intelligence historical baseline

Real public-source monthly history used by live and daily Food Intelligence runs.

- `mandi_history_national.csv` — Agmarknet state-wise monthly wholesale prices, rebuilt to national matched-state percent changes, January 2019 through December 2026.
- `cpi_panel_spliced.csv` — MoSPI retail CPI item indices, January 2018 through November 2026 (2012-base spliced to 2024-base).

These files replace the synthetic sine-wave series that previously lived under `tests/fixtures/food_intelligence/history/`. Offline tests may still overlay fixture snapshots for the current run month, but the seeded baseline is this real history.

Python computes every signal and the walk-forward backtest from this store. The LLM never calculates metrics.
