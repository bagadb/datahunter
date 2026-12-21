# Trade Intelligence historical baseline

Real daily port prints parsed from the bundled Paradip daily traffic reports (14–20 Dec 2026 traffic dates) and New Mangalore daily vessel positions (15, 16, 18, 19 and 21 Dec 2026), plus the single-day JNPA and Chennai sheets held for 21 Dec 2026.

Coal and steel fixtures currently expose only the latest monthly header, so they are context, not a backtest series. Grid-India is a daily file listing, not a congestion history.

`products/trade_intelligence/history.py` seeds from `port_daily.csv` and then appends each new daily snapshot as `daily_reports.yml` runs, so the walk-forward window grows with real accumulated prints. Missing values stay blank. Nothing in this baseline is synthesized.
