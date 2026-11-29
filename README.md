# SignalForge

**Real-time Data + AI lakehouse on Databricks**: streaming ingestion · medallion pipelines · Lakeflow orchestration · AI enrichment · Genie agent.

SignalForge turns social chatter about stocks into scored market signals (buzz, bullish/bearish sentiment, crowd price targets), checks them against live prices and analyst targets, and lets anyone query them through a Genie agent.

## Layout
Code is organized **by source**. Each source is self-contained, so adding one never touches the others.
```
src/signalforge/
├── setup/                 ONE-TIME: create_objects.py (catalog, schemas, volume, all tables)
├── ref/                   DAILY shared reference data: watchlist_snapshot.py
├── common/                shared helpers: ds convention, ds-partition replace, ingest log
└── sources/
    └── yfinance/          fetch.py (pure pandas) · tables.py (DDL) · job.py (daily ingest)
resources/
├── setup.job.yml          one-time job, no schedule
└── yfinance.job.yml       daily job: watchlist_snapshot → ingest (one daily job per source)
tests/                     mirrors src/
```
**Adding a source:** create `src/signalforge/sources/<name>/` with `fetch.py`, `tables.py` and `job.py`, then add `resources/<name>.job.yml`. Re-run the setup job once to create its tables (it discovers new sources automatically).

## Status
- [x] Daily yfinance job: daily prices, analyst price targets, analyst recommendations → bronze

## Run it
First-time setup (login, `.env`, secrets) is in [SETUP.md](SETUP.md).
```bash
uv sync                                           # creates .venv from uv.lock
uv run pytest                                     # unit tests, no Databricks needed
databricks bundle validate -t dev -p <profile>
databricks bundle deploy   -t dev -p <profile>
databricks bundle run setup          -t dev -p <profile>   # once: catalog, schemas, tables
databricks bundle run yfinance_daily -t dev -p <profile>   # daily (scheduled, paused by default)
```

**Prod** is never deployed by hand. Merging to `main` runs `.github/workflows/deploy.yml`, which deploys the `prod` target (catalog `signalforge_prod`, daily schedule on) as the `signalforge-cicd` service principal. See [docs/CICD.md](docs/CICD.md).

## Tables (catalog `signalforge_dev`)
**Convention:** every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). For facts, `ds` is the event date; for snapshots, it's the snapshot date. Data writes replace whole `ds` partitions (`INSERT ... REPLACE WHERE ds IN (...)`), so a partition always holds exactly its latest run, and re-running or backfilling a day never duplicates. `ops.ingest_log` is the exception: it's append-only, one row per ticker per run.

| Table | Grain | `ds` means |
|---|---|---|
| `ref.watchlist` | ticker × ds | snapshot date (read the latest ds) |
| `bronze.yf_daily_prices` | ticker × ds | trading date |
| `bronze.yf_price_targets` | ticker × ds | snapshot date |
| `bronze.yf_recommendations` | ticker × period × ds | snapshot date |
| `ops.ingest_log` | ticker × run | run date |

For analysis and learning only, not investment advice.
