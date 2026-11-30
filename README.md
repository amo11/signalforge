<div align="center">

# SignalForge

**Agentic, real-time Data + AI lakehouse on Databricks**<br>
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
![Agentic tables](https://img.shields.io/badge/%F0%9F%A4%96_agentic-tables-8A2BE2)
![Metric views](https://img.shields.io/badge/UC-metric_views-D4AF37)
![Genie](https://img.shields.io/badge/Genie-agent_as_code-8A2BE2)
![Benchmarks](https://img.shields.io/badge/agent-benchmarked_daily-3fb950)

</div>

SignalForge turns social chatter about stocks into scored market signals (buzz, bullish/bearish sentiment, crowd price targets), checks them against live prices and analyst targets, and lets anyone query them through a Genie agent.

**Live today:** a daily, ds-partitioned yfinance pipeline for 20 tickers (bronze → quality-checked silver → gold answer tables), running in **dev and prod**, deployed by **CI/CD** on every merge to `main`.

## Index
1. [Architecture](#architecture)
2. [What runs today](#what-runs-today)
3. [Tables](#tables)
4. [Silver layer](#silver-layer)
5. [Gold layer](#gold-layer)
6. [Metric views](#metric-views)
7. [Genie agent](#genie-agent)
8. [Data quality](#data-quality)
9. [Agentic tables](#agentic-tables)
10. [Fault tolerance](#fault-tolerance)
11. [Dev vs prod](#dev-vs-prod)
12. [Repo layout](#repo-layout)
13. [Getting started](#getting-started)
14. [CI/CD](#cicd)
15. [Roadmap](#roadmap)

## Architecture

<img alt="SignalForge architecture, top down: GitHub and Yahoo Finance on top; the medallion layers down the middle (ingest, bronze, build silver, silver, build gold, gold, metric views, Genie agent); supporting tables (watchlist, logs, quarantine, quality results, agent benchmark results) on the right; platform and agentic metadata on the left" src="docs/images/architecture-dark.png">

Read it **top down**. Sources are on top. The **medallion layers run down the middle**: each job step (green pill) sits right above the layer it writes, **bronze** (raw, as fetched) → **silver** (clean, checked, derived) → **gold** (one table per question) → **metrics** (governed measures as metric views), in their metal colors, and the **Genie agent** at the bottom, answering from gold and metrics. **Supporting tables** sit on the right, next to the step that writes them: the watchlist, the ingest log, quarantine, quality results and the agent's benchmark results. The **platform** is on the left: deploy, the one-time setup job, and the agentic metadata it applies to every table. **Blue** is deploy, **purple** is setup and metadata, **green** is the daily run. The only call that leaves Databricks at run time is ingest → Yahoo Finance over HTTPS.

## What runs today

| Job · task | When | What it does |
|---|---|---|
| `setup` · `create_objects` | Once per environment, and after every prod deploy | Creates the catalog, schemas, landing volume and every table (`IF NOT EXISTS`), applies the contracts, creates the metric views (and runs every measure once), then grants read-only access to `readers`. |
| `yfinance_daily` · `watchlist_snapshot` | Daily | Copies `seeds/watchlist.csv` into today's `ref.watchlist` partition. |
| `yfinance_daily` · `ingest` | Daily, 6:30pm ET Mon–Fri | Fetches prices, analyst price targets, recommendations and firm-level analyst actions (the last 60 days of them) from yfinance, logs every ticker, and rewrites the matching `ds` partitions. If more than 20% of tickers fail, it writes nothing. |
| `yfinance_daily` · `build_silver` | Daily, after ingest | Finds the bronze partitions that changed, applies the quality rules (bad rows → quarantine), builds the silver tables and logs every rule's result. |
| `yfinance_daily` · `build_gold` | Daily, after build_silver | Rebuilds the changed gold partitions: per-stock daily facts with analyst data joined as of each day, analyst change events, firm actions with readable headlines, and a whole-watchlist daily summary. |
| `genie_benchmarks` · `run_benchmarks` | Daily 7:30pm ET Mon–Fri, and after every prod deploy | Asks the Genie agent its 19 benchmark questions, lets Databricks grade each answer against reference SQL, logs every result and fails below 80% accuracy. |

Backfill any window without changing code. Each trading day is one `ds` partition, rewritten whole:
```bash
databricks bundle run yfinance_daily -t dev -p <profile> --params period=7d
databricks bundle run yfinance_daily -t dev -p <profile> --params ds=2026-11-20
databricks bundle run yfinance_daily -t dev -p <profile> --params full_refresh=true   # rebuild all silver and gold
databricks bundle run yfinance_daily -t dev -p <profile> --params actions_days=0      # load every firm action since 2012
```

## Tables

**Convention:** every table is `PARTITIONED BY (ds)`, with `ds` a STRING `YYYY-MM-DD` in New York time. Data writes replace whole partitions (`INSERT … REPLACE WHERE ds IN (…)`), so a partition always holds exactly its latest run, and re-runs and backfills never duplicate.

| Table | Grain | `ds` means | Write |
|---|---|---|---|
| `ref.watchlist` | ticker × ds | snapshot date | replace partition |
| `bronze.yf_daily_prices` | ticker × trading day (OHLCV, adj close) | trading date | replace partitions |
| `bronze.yf_price_targets` | ticker × day (analyst low/high/mean/median + raw JSON) | snapshot date | replace partitions |
| `bronze.yf_recommendations` | ticker × period × day | snapshot date | replace partitions |
| `bronze.yf_upgrades_downgrades` | ticker × firm × action timestamp (rating, firm's new and prior target) | action date | replace partitions (last 60 days daily) |
| `silver.daily_prices` | ticker × trading day + return, gap, range, volume vs 20d | trading date | replace partitions |
| `silver.analyst_targets` | ticker × day + upside, disagreement, change vs last snapshot | snapshot date | replace partitions |
| `silver.analyst_consensus` | ticker × calendar month × day + bullish %, 1–5 score | snapshot date | replace partitions |
| `silver.firm_actions` | ticker × firm × action + readable action, 1–5 rating score, target change | action date | replace partitions |
| `quarantine.silver_rejects` | rejected source row × failed rule (row as JSON) | ds of the row | replace partitions |
| `gold.ticker_daily` | ticker × trading day: returns 1/5/20d, volatility, analyst data as of that day, upside, change flags | trading date | replace partitions |
| `gold.analyst_events` | ticker × change × day: target raised/cut, consensus improved/worsened, with a one-line description | snapshot date | replace partitions |
| `gold.firm_actions` | ticker × firm × action: rating bucket, the firm's own target and its direction (split-safe), one-line headline | action date | replace partitions |
| `gold.market_daily` | trading day: breadth, avg/median return, top gainer/loser, unusual volume, targets raised/cut | trading date | replace partitions |
| `metrics.stock_performance` · `market_breadth` · `analyst_activity` · `firm_activity` | metric views over gold (see [Metric views](#metric-views)) | n/a (views) | live |
| `ops.ingest_log` | ticker × run (status, row counts, error) | run date | append-only |
| `ops.dq_results` | quality rule × table × run (checked, failed) | run date | append-only |
| `ops.genie_eval_results` | benchmark question × evaluation run (grade, reasons, Genie's SQL vs reference) | run date | append-only |

Every bronze row carries `_ingest_ts`, `_batch_id` and `_source`; every silver and gold row `_built_ts` and `_batch_id`. Full column-level reference: [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md).

## Silver layer

Silver turns raw bronze into **clean, typed, quality-checked tables with the derived measures analysis needs**, one per business concept, at the same grain as bronze.

| Silver table | Adds | Example |
|---|---|---|
| `daily_prices` | `return_1d` (on `adj_close`), `gap_pct`, `range_pct`, `avg_volume_20d`, `volume_vs_20d` | "NVDA −14.0% on 1.9× its usual volume" |
| `analyst_targets` | `upside_pct`, `target_spread_pct` (analyst disagreement), change vs the previous snapshot, `is_changed` | "AAPL consensus target raised 3% since yesterday" |
| `analyst_consensus` | Real `rec_month` (from bronze's relative `0m`/`-1m`), `total_analysts`, `bullish_pct`, `consensus_score` (1 = strong buy … 5 = strong sell) | "NVDA: 63 analysts, 78% bullish, score 2.1" |
| `firm_actions` | Readable `action` (upgrade, downgrade, initiate, maintain, reiterate), each firm's wording mapped to the same 1–5 score as the consensus, 0 targets as NULL, `target_chg_pct` | "Goldman Sachs, Buy (2): target 300 → 220, −26.7%" |

**Incremental and correct.** Each run finds the earliest bronze `ds` whose data is newer than what silver last built (`_ingest_ts` vs `_built_ts`) and rebuilds that partition **and every later one**, because later rows depend on earlier ones (previous close, 20-day volume, previous snapshot). A run with nothing new does nothing; `full_refresh=true` rebuilds everything. Writes are one `REPLACE WHERE` commit per table, like bronze.

## Gold layer

Gold is for **answers, not records**: one table per question people (and the agent) actually ask, built from silver only and keyed by **trading date** (firm actions by the date the firm published), so the snapshot-date and relative-period traps are resolved here once.

| Gold table | Answers | Built from |
|---|---|---|
| `ticker_daily` | "How is NVDA doing, and what do analysts think, on any given day?" Returns over 1, 5 and 20 days, 20-day volatility, unusual volume, analyst targets and consensus **as of that day**, upside to the target, and flags for what changed | `silver.daily_prices` + `analyst_targets` + `analyst_consensus` |
| `analyst_events` | "What changed with analysts this week?" One row per target raise/cut or consensus move, with old → new and a ready-to-quote description | `silver.analyst_targets` + `analyst_consensus` |
| `firm_actions` | "Which firms cut NVDA's target?", "What's Goldman's latest target for Apple?" One row per research firm action, with the rating bucket, the firm's own target and `target_direction` (raised, cut, new, removed, split_adjusted…), and a headline like "Melius Research downgrades NVDA to Hold (from Buy); target cut 315.00 -> 185.00 (-41.3%)" | `silver.firm_actions` |
| `market_daily` | "How was the market for our names today?" Advancers vs decliners, average and median return, top gainer and loser, unusual volume, targets raised and cut | `gold.ticker_daily` |

**No look-ahead.** Analyst data is joined **as of** each trading day: the latest snapshot on or before that day (within 30 days), never a later one, and two `fail` rules check it on every run. A backtest or an agent reading `ticker_daily` can never use information that wasn't known yet. Change flags fire only on the day a new snapshot arrives, so counting them counts real changes.

**Two kinds of analyst data, kept apart.** The consensus (`ticker_daily`, `analyst_events`) is Yahoo's daily average over its analyst panel and only has history from our first snapshot. Firm actions (`firm_actions`) are each research firm's own calls, with history back to 2012, dated by when the firm published. They come from different sets of analysts (for NVDA, the latest target of each of 32 firms averages $283 while the consensus says $242), so no measure mixes them. Firm targets are in dollars of their day: Yahoo doesn't split-adjust them, so a split shows up as `target_direction = split_adjusted` and is left out of raise/cut counts and target changes.

**Same engine as silver.** Silver and gold share one build engine (`common/build.py`): change detection (including secondary inputs, e.g. a new analyst snapshot rebuilds the trading days from its date on), quality rules from the contracts, the quality gate, and one `REPLACE WHERE` commit per table. Each layer only declares its specs.

## Metric views

Gold answers questions; **metric views define the numbers** those answers are made of. Each is a [Unity Catalog metric view](https://docs.databricks.com/aws/en/metric-views/) over a gold table: **dimensions** to slice by and **measures** that aggregate correctly whatever is selected, defined **once**, so a dashboard, Genie and a SQL query can't disagree on what "win rate" or "advance/decline ratio" means.

| Metric view | Built on | Dimensions | Measures (examples) |
|---|---|---|---|
| `metrics.stock_performance` | `gold.ticker_daily` + latest `ref.watchlist` (join) | date, week, month, ticker, company, asset type, unusual volume, has analyst coverage | `compounded_return`, `win_rate`, `avg_return_1d`, `median_return_1d`, `avg_volatility_20d`, `last_close`, `avg_upside_vs_close`, `avg_consensus_score`, `target_raises` (16 in total) |
| `metrics.market_breadth` | `gold.market_daily` | date, week, month, weekday | `advance_decline_ratio`, `up_day_share`, `avg_return_1d`, `best_day`, `worst_day`, `targets_raised` (12) |
| `metrics.analyst_activity` | `gold.analyst_events` + latest `ref.watchlist` | date, week, month, ticker, company, event type, metric | `net_target_revisions`, `target_raises`, `target_cuts`, `consensus_upgrades`, `avg_change_pct` (8) |
| `metrics.firm_activity` | `gold.firm_actions` + latest `ref.watchlist` | date, week, month, year, ticker, company, firm, action, rating, target direction | `net_upgrades`, `upgrades`, `downgrades`, `initiations`, `target_raises`, `avg_target_change`, `bullish_share`, `avg_rating_score`, `firms` (14) |

```sql
SELECT ticker, MEASURE(compounded_return) AS compounded_return, MEASURE(win_rate) AS win_rate
FROM signalforge_prod.metrics.stock_performance
WHERE trading_month = DATE '2026-11-01'
GROUP BY ALL
ORDER BY compounded_return DESC
```

**Why it matters.** A ratio can't be averaged: the A/D ratio for a week is `sum(advancers) / sum(decliners)`, not the average of the daily ratios, and a month's return is the daily returns chained, not summed. Metric views compute measures **after** grouping, so every slice is right. Composed measures (`win_rate = MEASURE(up_days) / days with a return`, `net_target_revisions = raises - cuts`) reuse other measures instead of copying SQL.

**As code, like the contracts.** Each view is one file in [`metric_views/`](metric_views/): the native metric view YAML (version 1.1, with display names, formats and **synonyms** for Genie) plus tags, **caveats**, what the view **can't answer** (no forecasts, watchlist only, …) and **at least 6 example questions** with SQL, all executed. The caveats and limits are folded into the view's Unity Catalog comment, so Genie sees them and declines out-of-scope questions instead of guessing. Then:
- **CI checks every definition without Spark**: the source tables have contracts, every column an expression uses exists in that table's contract (or the joined one), every dimension and measure has a comment and display name, and `MEASURE()` only refers to measures defined above it. A typo fails the PR, not a dashboard.
- **`setup` creates them** (`CREATE OR REPLACE VIEW … WITH METRICS`), tags them, and runs one query that evaluates every measure, so a definition Databricks rejects fails the deploy.
- They're in the [data dictionary](docs/DATA_DICTIONARY.md#metric-views) with every dimension, measure, expression and example.

Metric views are views, so they have no `ds` partitions of their own; they read the ds-partitioned gold tables live, so they're as fresh as the last `build_gold`.

## Genie agent

A **Genie space** ("SignalForge market analyst") lets anyone ask about the watchlist in plain English. It answers from the gold tables and metric views, and says plainly when a question is out of scope.

| Question | What Genie does |
|---|---|
| "Which stock did best over the last 5 trading days?" | Queries `metrics.stock_performance` with `MEASURE(compounded_return)` and answers "PLTR, +19.99%, up on all 5 days" |
| "Will NVDA go up next week?" | Declines: the space has history only, no forecasts, and offers NVDA's recent performance instead |
| "What is the price of Bitcoin?" | Declines: only the ~20 watchlist tickers are covered |
| "What's Morgan Stanley's latest price target on Apple?" | Reads the firm's latest row in `gold.firm_actions` that has a target |

**Nothing is configured in the UI: the space is code.** It deploys with the bundle (`genie_spaces` resource) to dev and prod, like the jobs:

| In the space | Comes from |
|---|---|
| Data sources: 4 metric views, 4 gold tables, the watchlist | [`genie/space.yml`](genie/space.yml) |
| Instructions: where to look, what `ds` and "latest" mean, returns as percentages, NULL handling, no look-ahead, consensus vs firm-level analyst data, scope | `genie/space.yml`, plus every metric view's **can't answer** list |
| **40 example questions with SQL** | The table contracts and metric views (the same, already executed, examples as the data dictionary) |
| Entity matching on `ticker`, `company_name`, `firm`, `action`, `event_type` | `genie/space.yml` ("Tesla" → `TSLA`, "Goldman" → `Goldman Sachs`) |
| **19 benchmark questions** with reference SQL | `genie/space.yml`, phrased differently from the examples |

`src/signalforge/genie/space.py` combines them into [`resources/genie.space.yml`](resources/genie.space.yml) with `${var.catalog}` in every name. CI fails if that file is stale, if an example or benchmark reads a table outside the space, or if a benchmark repeats an example question (it would test copying, not understanding).

**Benchmarked like data quality.** The `genie_benchmarks` job asks Genie every benchmark question. Databricks grades each answer by comparing its **result** with the reference result (different but equivalent SQL still counts). The job appends every grade, with Genie's SQL and the reason for any miss, to `ops.genie_eval_results`, and fails below 80%. It runs after every prod deploy, so a change that makes the agent worse shows up red on the merge, and daily, because the data changes.

## Data quality

Quality rules are **declared in each silver table's contract**, next to its column descriptions, so people, CI and agents all see the same rules:

```yaml
quality:
  - name: consistent_ohlc
    check: low <= least(open, close) * 1.0001 AND high >= greatest(open, close) * 0.9999
    action: quarantine
    description: The low/high must bracket open and close (0.01% tolerance for rounding).
```

| Action | Runs on | Failing rows | Logged in |
|---|---|---|---|
| `quarantine` | source rows, before the transform | kept out of silver and stored in `quarantine.silver_rejects` with the rule name and the full row as JSON | `ops.dq_results` |
| `warn` | output rows | kept, counted (e.g. a >50% daily move) | `ops.dq_results` |
| `fail` | output rows | **the table is not written** and the run fails (e.g. gold's no-look-ahead and breadth-adds-up rules) | `ops.dq_results` |

- **Nothing is dropped silently:** every row missing from silver is in quarantine with its reason, and NULL counts as a failure.
- **Quality gate:** if any quarantine rule rejects more than 20% of rows, or any `fail` rule fails, that table is **not written** and the run fails; that's a break, not bad luck.
- **First real catch:** on the first run, `has_analysts` quarantined GME's `-1m` month, which Yahoo returned with zero analysts in every rating.

## Agentic tables

Every table is built to be understood by an **AI agent** (Genie, an LLM, a notebook assistant), not only by the person who wrote it. An agent pointed at the catalog can tell what each table is for, what every column means and in which unit, how tables join, and which traps to avoid, without reading the code.

**Metadata as code.** One YAML contract per table in [`contracts/`](contracts/) is the single source of truth:

| In the contract | Lands in Unity Catalog as | Why an agent needs it |
|---|---|---|
| Description, **grain**, **what `ds` means**, refresh, key caveat | Table comment | `ds` is a trading date in one table and a snapshot date in another; that's the #1 way to get a wrong answer |
| Every column: description, **unit**, allowed values, example | Column comment + `unit` column tag | "Is this USD, shares or analyst counts?" is answered in the catalog |
| `layer`, `domain`, `source`, `refresh`, `contains_pii` | Table tags | Filter and discover tables by purpose; governance at a glance |
| Primary key | Informational `PRIMARY KEY` constraint | Tells agents the grain and how to join without double counting |
| Joins and caveats | Data dictionary + notebook | e.g. "`period` is relative to `ds`; convert before comparing" |
| **Example questions with SQL** | Data dictionary + notebook + **Genie** (as its example SQL) | Few-shot examples of correct queries |
| Metric views: measures, dimensions, display names, **synonyms**, caveats, **what it can't answer** | `metrics.*` metric views (from `metric_views/*.yml`) | "Win rate" and "A/D ratio" mean one thing everywhere; synonyms map "total return" or "breadth" to the right measure |

**Kept true automatically:**
- The `setup` job applies the contracts on every deploy. Comments and keys are diffed first, so a no-op deploy changes nothing.
- **CI fails a PR** if a table has no contract, a column has no description, the contract and DDL disagree, or the dictionary is stale.
- Setup also refuses to run if a live table has drifted from its contract.
- Every example query was executed against the real tables.

**Two kinds of agent, two entry points:**

| Agent | Finds the metadata in |
|---|---|
| **Data agents** inside Databricks (Genie, Databricks Assistant) | Unity Catalog: comments, tags and keys, applied from the contracts |
| **Coding agents** on the repo (Claude Code, Codex, Cursor, Copilot) | [`AGENTS.md`](AGENTS.md) at the root (`CLAUDE.md` imports it): where the dictionary, contracts and notebook are, the data rules, how to add a table, the commands and workflow rules |

**Read it:** [`docs/DATA_DICTIONARY.md`](docs/DATA_DICTIONARY.md) (generated from the contracts) and the [`notebooks/explore_signalforge`](notebooks/explore_signalforge.py) notebook. The notebook shows what the catalog says about itself, freshness and coverage checks, the contract example questions run live, a worked price vs analyst-consensus analysis, and pitfalls.

## Fault tolerance

The pipeline assumes the source **will** fail: free APIs time out, rate-limit and return gaps. A bad run should never corrupt or delete good data, and recovery should need no manual work.

| Failure | What happens | Why it's safe |
|---|---|---|
| One API call errors | Retried with exponential backoff (2 retries per ticker), then the task retries once | Transient errors usually clear up without anyone noticing |
| One ticker keeps failing | Logged as `fail` in `ops.ingest_log`; the other tickers are written | One bad symbol never blocks the rest |
| A failed ticker already has data in the partitions being rewritten | **Its last good rows are carried forward** into the same atomic commit, with their original `_batch_id` | One failed call never deletes history. Without this, a partition replace would drop the ticker from every day in the window |
| Analyst data missing (e.g. ETFs) | Prices are still written; the gap is noted in the log | Optional data never costs required data |
| More than 20% of tickers fail (source outage) | The run fails **before writing anything** | An outage can't overwrite good partitions with a half-empty batch |
| Yahoo hasn't published today's bar yet, or revises a day | Each run re-fetches a **rolling 5-day window** and rewrites those partitions | Late and corrected data fixes itself on the next run |
| The job dies halfway | Each table is one `INSERT … REPLACE WHERE ds IN (…)` commit | Readers see the old partition or the new one, never a mix |
| Re-running any day (retry, backfill) | Same input, same partitions, same result | Idempotent: re-runs and backfills never duplicate |
| A source row is bad (negative price, high < low, zero analysts) | Kept out of silver and stored in `quarantine.silver_rejects` with the rule; counted in `ops.dq_results` | Bad data never reaches analysis, and nothing disappears without a trace |
| An upstream break makes many rows bad | A quarantine rule rejecting > 20% stops that silver table **before writing** | Yesterday's good silver stays in place instead of being replaced by a gutted batch |
| A gold row could see the future (an analyst snapshot taken after that trading day) | As-of joins only use snapshots on or before the day; `fail` rules re-check every run and block the write | No look-ahead bias in anything built on gold |
| Silver or gold fails or is skipped one day | The next run rebuilds from the earliest source `ds` it hasn't built yet | Catches up automatically, and dependent days (returns, 20-day volume) stay correct |
| A table is missing in an environment | The daily job fails fast and points to the `setup` job | Daily jobs never change the schema by accident |
| Two prod deploys at once | Queued by the deploy workflow's concurrency group | No racing deploys |

**Example:** Wednesday's run fetches Mon–Wed, and TSLA's call fails. AAPL and NVDA are rewritten as usual. TSLA's Monday and Tuesday rows are read back and written into the same commit. TSLA's Wednesday row is missing and logged as `fail`, and Thursday's run (Tue–Thu) fills it automatically. A ticker **removed from the watchlist** isn't "failed", so it correctly drops out of new partitions.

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
AGENTS.md · CLAUDE.md        instructions for coding agents (CLAUDE.md imports AGENTS.md)
databricks.yml               bundle: dev + prod targets (no workspace URL in git)
resources/
├── setup.job.yml            one-time job, no schedule
├── yfinance.job.yml         daily job: watchlist_snapshot → ingest → build_silver → build_gold
├── genie.space.yml          the Genie space (generated from genie/space.yml + contracts + metric views)
└── genie.job.yml            Genie benchmarks: daily and after every prod deploy
src/signalforge/
├── setup/                   create_objects.py (catalog, schemas, tables, metadata) · grants.py
├── metadata/                contracts.py (load, validate, apply) · metric_views.py (validate, create) · dictionary.py
├── genie/                   space.py (generates the space resource) · run_benchmarks.py + benchmarks.py
├── ref/                     watchlist_snapshot.py
├── silver/                  tables.py · specs.py (one spec per silver table)
├── gold/                    tables.py · specs.py (one spec per gold table, as-of joins)
├── common/                  build.py + build_job.py (shared silver/gold engine) · quality.py · spec.py
│                            ds rule · ds-partition helpers · Spark I/O + ingest log
└── sources/
    └── yfinance/            fetch.py (pure pandas) · tables.py (DDL) · job.py (daily ingest)
contracts/<schema>/<table>.yml  one metadata contract per table (descriptions, units, keys, tags, examples)
metric_views/<name>.yml      one UC metric view per file (dimensions, measures, synonyms, examples)
genie/space.yml              the Genie space: tables, instructions, sample questions, benchmarks
notebooks/                   explore_signalforge.py: start-here usage notebook (deployed to the workspace)
tests/                       mirrors src/, no Spark or network needed
.github/workflows/           ci.yml · deploy.yml
docs/                        DATA_DICTIONARY.md (generated) · CICD.md · images/
```
**Adding a source:** create `src/signalforge/sources/<name>/` with `fetch.py`, `tables.py` and `job.py`, add `resources/<name>.job.yml` and a contract per new table in `contracts/`, then merge. The deploy re-runs setup, which creates the new tables and describes them.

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
merge to main  →  Deploy: CI → databricks bundle deploy -t prod → bundle run setup -t prod → deploy again → bundle run genie_benchmarks -t prod
```
Prod is never deployed by hand. GitHub Actions authenticates as a service principal with OAuth, and its credentials live only in the GitHub `prod` environment. Details: [docs/CICD.md](docs/CICD.md).

## Roadmap

- [x] Daily yfinance ingestion → bronze (dev + prod)
- [x] CI/CD with a service-principal prod deploy
- [x] Fault tolerance: retries, failure threshold, carry-forward for failed tickers, self-healing window
- [x] Agentic tables: metadata as code (descriptions, units, keys, tags, example SQL), enforced in CI
- [x] Silver: clean daily prices, analyst targets and consensus with derived measures; quality rules in contracts, quarantine, quality gate
- [x] Gold: per-stock daily facts with as-of analyst data, analyst change events, whole-watchlist daily summary; no-look-ahead rules
- [x] Metric views: stock performance, market breadth and analyst activity measures defined once in Unity Catalog, checked in CI
- [x] Genie agent over gold and metric views: space as code, 40 example SQLs from the contracts, 19 benchmarks run daily and on every deploy
- [x] Firm-level analyst actions: every upgrade, downgrade and price target by firm since 2012, in bronze, silver, gold, a metric view and Genie
- [ ] Bluesky Jetstream listener: live `$TICKER` posts
- [ ] Silver for social posts: cleaning, dedupe, AI sentiment and price-target extraction
- [ ] Gold for social: buzz vs price, crowd vs analyst targets, caller scorecard

---
<sub>Author: Amoli Dave · For analysis and learning only, not investment advice.</sub>
