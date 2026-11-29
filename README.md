<div align="center">

# SignalForge

**Real-time Data + AI lakehouse on Databricks**<br>
streaming ingestion · medallion pipelines · Lakeflow orchestration · AI enrichment · Genie agent

[![CI](https://github.com/amo11/signalforge/actions/workflows/ci.yml/badge.svg)](https://github.com/amo11/signalforge/actions/workflows/ci.yml)
[![Deploy to prod](https://github.com/amo11/signalforge/actions/workflows/deploy.yml/badge.svg)](https://github.com/amo11/signalforge/actions/workflows/deploy.yml)

![Databricks](https://img.shields.io/badge/Databricks-Free_Edition-FF3621?logo=databricks&logoColor=white)
![Apache Spark](https://img.shields.io/badge/Apache_Spark-serverless-E25A1C?logo=apachespark&logoColor=white)
![Delta Lake](https://img.shields.io/badge/Delta_Lake-ds--partitioned-00ADD4)
![Unity Catalog](https://img.shields.io/badge/Unity_Catalog-dev_%2B_prod-1B3139)
![Lakeflow Jobs](https://img.shields.io/badge/Lakeflow-Jobs-FF3621)
![Asset Bundles](https://img.shields.io/badge/Databricks-Asset_Bundles-FF3621?logo=databricks&logoColor=white)
<br>
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![uv](https://img.shields.io/badge/uv-locked_deps-DE5FE9)
![pytest](https://img.shields.io/badge/tested_with-pytest-0A9EDC?logo=pytest&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub_Actions-2088FF?logo=githubactions&logoColor=white)
![Data](https://img.shields.io/badge/data-free_APIs-3fb950)

</div>

SignalForge turns social chatter about stocks into scored market signals (buzz, bullish/bearish sentiment, crowd price targets), checks them against live prices and analyst targets, and lets anyone query them through a Genie agent.

**Live today:** a daily, ds-partitioned yfinance pipeline for 20 tickers, running in **dev and prod**, deployed by **CI/CD** on every merge to `main`.

## Index
1. [Architecture](#architecture)
2. [What runs today](#what-runs-today)
3. [Tables](#tables)
4. [Dev vs prod](#dev-vs-prod)
5. [Repo layout](#repo-layout)
6. [Getting started](#getting-started)
7. [CI/CD](#cicd)
8. [Roadmap](#roadmap)

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dark.png">
  <img alt="SignalForge architecture: GitHub repo and Yahoo Finance outside Databricks; workspace files, a one-time setup job, a daily job (watchlist_snapshot, ingest) and Unity Catalog tables inside" src="docs/images/architecture-light.png">
</picture>

**Dashed gray** is outside Databricks, **orange** is inside the workspace. **Blue** is deploy, **purple** is the one-time setup job, **green** is the daily run. The only call that leaves Databricks at run time is ingest → Yahoo Finance over HTTPS.

## What runs today

| Job · task | When | What it does |
|---|---|---|
| `setup` · `create_objects` | Once per environment, and after every prod deploy | Creates the catalog, schemas, landing volume and every table (`IF NOT EXISTS`), then grants read-only access to `readers`. |
| `yfinance_daily` · `watchlist_snapshot` | Daily | Copies `seeds/watchlist.csv` into today's `ref.watchlist` partition. |
| `yfinance_daily` · `ingest` | Daily, 6:30pm ET Mon–Fri | Fetches prices, analyst price targets and recommendations from yfinance, logs every ticker, and rewrites the matching `ds` partitions. If more than 20% of tickers fail, it writes nothing. |

Backfill any window without changing code. Each trading day is one `ds` partition, rewritten whole:
```bash
databricks bundle run yfinance_daily -t dev -p <profile> --params period=7d
databricks bundle run yfinance_daily -t dev -p <profile> --params ds=2026-11-20
```

## Tables

**Convention:** every table is `PARTITIONED BY (ds)`, with `ds` a STRING `YYYY-MM-DD` in New York time. Data writes replace whole partitions (`INSERT … REPLACE WHERE ds IN (…)`), so a partition always holds exactly its latest run, and re-runs and backfills never duplicate.

| Table | Grain | `ds` means | Write |
|---|---|---|---|
| `ref.watchlist` | ticker × ds | snapshot date | replace partition |
| `bronze.yf_daily_prices` | ticker × trading day (OHLCV, adj close) | trading date | replace partitions |
| `bronze.yf_price_targets` | ticker × day (analyst low/high/mean/median + raw JSON) | snapshot date | replace partitions |
| `bronze.yf_recommendations` | ticker × period × day | snapshot date | replace partitions |
| `ops.ingest_log` | ticker × run (status, row counts, error) | run date | append-only |

Every bronze row also carries `_ingest_ts`, `_batch_id` and `_source` for lineage.

## Dev vs prod

| | `dev` | `prod` |
|---|---|---|
| Deployed by | a developer, from their laptop | GitHub Actions only, on merge to `main` |
| Runs as | the developer | `signalforge-cicd` service principal |
| Catalog | `signalforge_dev` | `signalforge_prod` (read-only for people) |
| Daily schedule | paused | on |

## Repo layout

Code is organized **by source**, so adding one never touches the others. One-time work lives in `setup/`, separate from the daily jobs.
```
databricks.yml               bundle: dev + prod targets (no workspace URL in git)
resources/
├── setup.job.yml            one-time job, no schedule
└── yfinance.job.yml         daily job: watchlist_snapshot → ingest
src/signalforge/
├── setup/                   create_objects.py (catalog, schemas, tables) · grants.py
├── ref/                     watchlist_snapshot.py
├── common/                  ds rule · ds-partition helpers · Spark I/O + ingest log
└── sources/
    └── yfinance/            fetch.py (pure pandas) · tables.py (DDL) · job.py (daily ingest)
tests/                       mirrors src/, no Spark or network needed
.github/workflows/           ci.yml · deploy.yml
docs/                        CICD.md · images/
```
**Adding a source:** create `src/signalforge/sources/<name>/` with `fetch.py`, `tables.py` and `job.py`, add `resources/<name>.job.yml`, and merge. The deploy re-runs setup, which creates the new tables.

## Getting started

Full first-time setup (login, `.env`) is in [SETUP.md](SETUP.md). Nothing tied to a person or machine is in git.
```bash
uv sync                                                    # .venv from uv.lock (Python 3.11)
uv run pytest                                              # unit tests
databricks bundle deploy   -t dev -p <profile>
databricks bundle run setup          -t dev -p <profile>   # once: catalog, schemas, tables
databricks bundle run yfinance_daily -t dev -p <profile>   # the daily job
```

## CI/CD

```
PR into main   →  CI:     uv sync --locked → pytest → databricks bundle validate -t prod
merge to main  →  Deploy: CI → databricks bundle deploy -t prod → bundle run setup -t prod
```
Prod is never deployed by hand. GitHub Actions authenticates as a service principal with OAuth, and its credentials live only in the GitHub `prod` environment. Details: [docs/CICD.md](docs/CICD.md).

## Roadmap

- [x] Daily yfinance ingestion → bronze (dev + prod)
- [x] CI/CD with a service-principal prod deploy
- [ ] Bluesky Jetstream listener: live `$TICKER` posts
- [ ] Silver: cleaning, dedupe, AI sentiment and price-target extraction
- [ ] Gold: buzz vs price, crowd vs analyst targets, caller scorecard
- [ ] Genie agent over gold

---
<sub>Author: Amoli Dave · For analysis and learning only, not investment advice.</sub>
