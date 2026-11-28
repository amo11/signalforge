# SignalForge

**Real-time Data + AI lakehouse on Databricks**: streaming ingestion · medallion pipelines · Lakeflow orchestration · AI enrichment · Genie agent.

SignalForge turns social chatter about stocks into scored market signals (buzz, bullish/bearish sentiment, crowd price targets), checks them against live prices and analyst targets, and lets anyone query them through a Genie agent.

## Layout
Code is organized **by source**. Each source is self-contained, so adding one never touches the others.
```
src/signalforge/
├── bootstrap.py           shared setup: catalog, schemas, volume, ref/ops tables + each source's tables
├── common/                shared helpers: ds convention, MERGE by ds, ingest log
└── sources/
    └── yfinance/          fetch.py (pure pandas) · tables.py (DDL) · job.py (Lakeflow Job entry)
resources/
└── yfinance.job.yml       one Lakeflow Job per source
tests/                     mirrors src/
```
**Adding a source:** create `src/signalforge/sources/<name>/` with `fetch.py`, `tables.py` and `job.py`, then add `resources/<name>.job.yml`. Bootstrap discovers it automatically.

## Status
- [x] Daily yfinance job: daily prices, analyst price targets, analyst recommendations → bronze

## Run it
First-time setup (login, `.env`, secrets) is in [SETUP.md](SETUP.md).
```bash
uv sync                                           # creates .venv from uv.lock
uv run pytest                                     # unit tests, no Databricks needed
databricks bundle validate -t dev -p <profile>
databricks bundle deploy   -t dev -p <profile>
databricks bundle run yfinance_daily -t dev -p <profile>
```

## Tables (catalog `signalforge_dev`)
**Convention:** every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). For facts, `ds` is the event date; for snapshots, it's the snapshot date. Writes are idempotent per `ds`, so re-running a day never duplicates.

| Table | Grain | `ds` means |
|---|---|---|
| `ref.watchlist` | ticker × ds | snapshot date (read the latest ds) |
| `bronze.yf_daily_prices` | ticker × ds | trading date |
| `bronze.yf_price_targets` | ticker × ds | snapshot date |
| `bronze.yf_recommendations` | ticker × period × ds | snapshot date |
| `ops.ingest_log` | ticker × run | run date |

For analysis and learning only, not investment advice.
