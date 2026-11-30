# Data dictionary

<!-- Generated from contracts/ by `uv run python src/signalforge/metadata/dictionary.py`. Do not edit by hand. -->

Every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). The same descriptions, tags and primary keys are applied to Unity Catalog by the `setup` job, so Genie and other agents see exactly what is written here.

| Table | Grain | `ds` means |
|---|---|---|
| [`ref.watchlist`](#refwatchlist) | one row per ticker per snapshot day | snapshot date (America/New_York) the watchlist was loaded |
| [`bronze.yf_daily_prices`](#bronzeyf_daily_prices) | one row per ticker per trading day | the trading date of the bar (exchange-local, America/New_York), NOT the date the job ran |
| [`bronze.yf_price_targets`](#bronzeyf_price_targets) | one row per ticker per snapshot day | snapshot date, the day the job ran (America/New_York), NOT a trading or rating date |
| [`bronze.yf_recommendations`](#bronzeyf_recommendations) | one row per ticker per period per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`bronze.yf_upgrades_downgrades`](#bronzeyf_upgrades_downgrades) | one row per ticker per firm per action timestamp | the action date (grade_ts in America/New_York), NOT the day the job ran |
| [`silver.analyst_consensus`](#silveranalyst_consensus) | one row per ticker per rec_month per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`silver.analyst_targets`](#silveranalyst_targets) | one row per ticker per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`silver.daily_prices`](#silverdaily_prices) | one row per ticker per trading day | the trading date of the bar (exchange-local, America/New_York) |
| [`silver.firm_actions`](#silverfirm_actions) | one row per ticker per firm per action timestamp | the action date (action_ts in America/New_York) |
| [`gold.analyst_events`](#goldanalyst_events) | one row per ticker per event type per snapshot day | the snapshot date the change was first seen (America/New_York) |
| [`gold.firm_actions`](#goldfirm_actions) | one row per ticker per firm per action timestamp | the action date (action_ts in America/New_York); can be a weekend, unlike ticker_daily |
| [`gold.market_daily`](#goldmarket_daily) | one row per trading day | the trading date (America/New_York) |
| [`gold.ticker_daily`](#goldticker_daily) | one row per ticker per trading day | the trading date (exchange-local, America/New_York) |
| [`quarantine.silver_rejects`](#quarantinesilver_rejects) | one row per rejected source row per failed rule | the ds of the rejected source row (same meaning as in the source table) |
| [`ops.dq_results`](#opsdq_results) | one row per rule per table per build run | the run date (America/New_York) |
| [`ops.genie_eval_results`](#opsgenie_eval_results) | one row per benchmark question per evaluation run | the run date (America/New_York) |
| [`ops.ingest_log`](#opsingest_log) | one row per ticker per job run | the run date (America/New_York), i.e. the job's ds parameter |

**Metric views** (schema `metrics`, views, so no `ds` partitions of their own): dimensions and measures defined once in Unity Catalog. Query them with `MEASURE(<measure>)` and `GROUP BY` the dimensions you want.

| Metric view | Built on | Dimensions | Measures |
|---|---|---|---|
| [`metrics.analyst_activity`](#metricsanalyst_activity) | `gold.analyst_events`, `ref.watchlist` | 7 | 8 |
| [`metrics.firm_activity`](#metricsfirm_activity) | `gold.firm_actions`, `ref.watchlist` | 10 | 14 |
| [`metrics.market_breadth`](#metricsmarket_breadth) | `gold.market_daily` | 4 | 12 |
| [`metrics.stock_performance`](#metricsstock_performance) | `gold.ticker_daily`, `ref.watchlist` | 8 | 16 |

## `ref.watchlist`

The list of stock and ETF tickers SignalForge tracks, snapshotted once per day from seeds/watchlist.csv. Every source job reads the latest snapshot to decide what to fetch.

| | |
|---|---|
| **Grain** | one row per ticker per snapshot day |
| **`ds` means** | snapshot date (America/New_York) the watchlist was loaded |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily, task watchlist_snapshot of the signalforge_yfinance_daily job (6:30pm ET Mon-Fri); rewrites that day's partition |
| **Source** | seeds/watchlist.csv in the git repo |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=ref`, `refresh=daily`, `source=seed_csv` |

**Watch out**

- Read the latest ds for the current list; older partitions show what was tracked on that day.
- is_active = false keeps a ticker listed but stops ingestion for it.

**Joins**

- Any table ON ticker. For current names/types use the latest ds: WHERE ds = (SELECT max(ds) FROM ref.watchlist).

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol, upper case. |  | `TSLA` |
| `company_name` | Company or fund name. |  | `Tesla, Inc.` |
| `asset_type` | Kind of instrument. ETFs have no analyst targets or recommendations. | stock, etf |  |
| `requires_cashtag` | True when the ticker is also a common word (e.g. HOOD), so social posts only count it when written as $TICKER. |  |  |
| `is_active` | False = keep listed but stop fetching it. |  |  |
| `_loaded_at` | When this snapshot row was written. | timestamp UTC |  |
| `ds` 🔑 | Snapshot date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |

<details><summary><b>Q:</b> Which tickers are tracked right now, and which are ETFs?</summary>

```sql
SELECT ticker, company_name, asset_type
FROM ref.watchlist
WHERE ds = (SELECT max(ds) FROM ref.watchlist) AND is_active
ORDER BY asset_type, ticker
```

</details>

## `bronze.yf_daily_prices`

Daily OHLCV price bars for every watchlist ticker, from Yahoo Finance via yfinance. Raw values as returned, one row per trading day; the base for returns, volatility and price-vs-target analysis.

| | |
|---|---|
| **Grain** | one row per ticker per trading day |
| **`ds` means** | the trading date of the bar (exchange-local, America/New_York), NOT the date the job ran |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily 6:30pm ET Mon-Fri; each run rewrites the last 5 trading days so late or corrected bars fix themselves |
| **Source** | Yahoo Finance via yfinance Ticker.history(interval='1d', auto_adjust=False) |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=bronze`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Use adj_close (not close) for returns across days; close is not adjusted for splits and dividends.
- Only trading days exist (no weekends or market holidays such as Thanksgiving).
- If a ticker's fetch failed, its previous rows are carried forward unchanged (see _batch_id and ops.ingest_log).

**Joins**

- ref.watchlist ON ticker (latest ds) for company name and asset type
- bronze.yf_price_targets ON ticker AND ds (targets exist only on days the job ran)

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `open` | First traded price of the day, unadjusted. | USD |  |
| `high` | Highest traded price of the day, unadjusted. | USD |  |
| `low` | Lowest traded price of the day, unadjusted. | USD |  |
| `close` | Last traded price of the day, unadjusted. Use adj_close for returns. | USD |  |
| `adj_close` | Close adjusted for splits and dividends. Use this for returns and charts over time. | USD |  |
| `volume` | Number of shares traded that day. | shares |  |
| `ds` 🔑 | Trading date of the bar, daily partition, YYYY-MM-DD. |  | `2026-11-27` |
| `_ingest_ts` | When this row was written (UTC). Carried-forward rows keep their original value. | timestamp UTC |  |
| `_batch_id` | Id of the job run that wrote this row. Join to ops.ingest_log.batch_id. |  |  |
| `_source` | Source system that produced this row, e.g. yfinance. |  |  |

<details><summary><b>Q:</b> What was each stock's 1-day return on the latest trading day?</summary>

```sql
SELECT ticker, ds,
       round(adj_close / lag(adj_close) OVER (PARTITION BY ticker ORDER BY ds) - 1, 4) AS return_1d
FROM bronze.yf_daily_prices
QUALIFY ds = max(ds) OVER ()
ORDER BY return_1d DESC
```

</details>

<details><summary><b>Q:</b> Which tickers traded unusually high volume today versus their recent average?</summary>

```sql
SELECT ticker, ds, volume,
       round(volume / avg(volume) OVER (PARTITION BY ticker ORDER BY ds ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING), 2) AS volume_vs_5d
FROM bronze.yf_daily_prices
QUALIFY ds = max(ds) OVER ()
ORDER BY volume_vs_5d DESC
```

</details>

## `bronze.yf_price_targets`

Wall Street analyst 12-month price targets per ticker (low, high, mean, median) plus the price Yahoo reported alongside them. A daily snapshot of the current consensus; Yahoo offers no history, so history builds up one snapshot per run.

| | |
|---|---|
| **Grain** | one row per ticker per snapshot day |
| **`ds` means** | snapshot date, the day the job ran (America/New_York), NOT a trading or rating date |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily 6:30pm ET Mon-Fri; each run writes that day's snapshot partition |
| **Source** | Yahoo Finance via yfinance Ticker.analyst_price_targets |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=bronze`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Cannot be backfilled; the first snapshot is the first day the job ran.
- ETFs (asset_type = etf in ref.watchlist) have no analyst targets, so they have no rows.
- Upside = target_mean / current_price - 1; compare targets with prices on the same ds.

**Joins**

- bronze.yf_daily_prices ON ticker AND ds for the closing price on the same day
- ref.watchlist ON ticker (latest ds) for company name

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `AAPL` |
| `current_price` | Price Yahoo reported together with the targets (intraday or last close at snapshot time). | USD |  |
| `target_low` | Lowest analyst 12-month price target. | USD |  |
| `target_high` | Highest analyst 12-month price target. | USD |  |
| `target_mean` | Mean of all analyst 12-month price targets (the usual consensus target). | USD |  |
| `target_median` | Median analyst 12-month price target (less sensitive to one extreme analyst). | USD |  |
| `payload` | Raw JSON exactly as returned by yfinance, kept for audit and reprocessing. | JSON string |  |
| `ds` 🔑 | Snapshot date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |
| `_ingest_ts` | When this row was written (UTC). Carried-forward rows keep their original value. | timestamp UTC |  |
| `_batch_id` | Id of the job run that wrote this row. Join to ops.ingest_log.batch_id. |  |  |
| `_source` | Source system that produced this row, e.g. yfinance. |  |  |

<details><summary><b>Q:</b> Which stocks have the most analyst upside right now?</summary>

```sql
SELECT ticker, current_price, target_mean,
       round(target_mean / current_price - 1, 3) AS upside_pct
FROM bronze.yf_price_targets
WHERE ds = (SELECT max(ds) FROM bronze.yf_price_targets)
ORDER BY upside_pct DESC
```

</details>

<details><summary><b>Q:</b> Where do analysts disagree the most?</summary>

```sql
SELECT ticker, target_low, target_high,
       round((target_high - target_low) / target_mean, 2) AS target_spread
FROM bronze.yf_price_targets
WHERE ds = (SELECT max(ds) FROM bronze.yf_price_targets)
ORDER BY target_spread DESC
```

</details>

## `bronze.yf_recommendations`

Analyst recommendation trend: how many analysts rate each stock strong buy, buy, hold, sell or strong sell, for the current month and the 3 months before. A daily snapshot.

| | |
|---|---|
| **Grain** | one row per ticker per period per snapshot day |
| **`ds` means** | snapshot date, the day the job ran (America/New_York) |
| **Primary key** | `ds, ticker, period` |
| **Refresh** | daily 6:30pm ET Mon-Fri; each run writes that day's snapshot partition |
| **Source** | Yahoo Finance via yfinance Ticker.recommendations |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=bronze`, `refresh=daily`, `source=yfinance` |

**Watch out**

- period is RELATIVE to ds: 0m = the month of ds, -1m = the month before. Convert to a calendar month (add_months(trunc(ds,'MM'), n)) before comparing snapshots.
- For the current consensus use period = '0m' on the latest ds.
- ETFs have no analyst coverage, so they have no rows.

**Joins**

- bronze.yf_price_targets ON ticker AND ds (same snapshot day)
- ref.watchlist ON ticker (latest ds) for company name

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `period` 🔑 | Month the counts refer to, relative to ds. | 0m (month of ds), -1m, -2m, -3m |  |
| `strong_buy` | Number of analysts rating the stock Strong Buy. | analysts |  |
| `buy` | Number of analysts rating the stock Buy. | analysts |  |
| `hold` | Number of analysts rating the stock Hold. | analysts |  |
| `sell` | Number of analysts rating the stock Sell. | analysts |  |
| `strong_sell` | Number of analysts rating the stock Strong Sell. | analysts |  |
| `ds` 🔑 | Snapshot date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |
| `_ingest_ts` | When this row was written (UTC). Carried-forward rows keep their original value. | timestamp UTC |  |
| `_batch_id` | Id of the job run that wrote this row. Join to ops.ingest_log.batch_id. |  |  |
| `_source` | Source system that produced this row, e.g. yfinance. |  |  |

<details><summary><b>Q:</b> Which stocks do analysts like most right now?</summary>

```sql
SELECT ticker, strong_buy + buy AS bullish, hold, sell + strong_sell AS bearish,
       round((strong_buy + buy) / (strong_buy + buy + hold + sell + strong_sell), 2) AS pct_bullish
FROM bronze.yf_recommendations
WHERE ds = (SELECT max(ds) FROM bronze.yf_recommendations) AND period = '0m'
ORDER BY pct_bullish DESC
```

</details>

<details><summary><b>Q:</b> Is analyst sentiment on NVDA improving over the last 3 months?</summary>

```sql
SELECT add_months(trunc(to_date(ds), 'MM'), cast(replace(period, 'm', '') AS INT)) AS rec_month,
       strong_buy, buy, hold, sell, strong_sell
FROM bronze.yf_recommendations
WHERE ticker = 'NVDA' AND ds = (SELECT max(ds) FROM bronze.yf_recommendations)
ORDER BY rec_month
```

</details>

## `bronze.yf_upgrades_downgrades`

Firm-level analyst actions per ticker as Yahoo reports them: every upgrade, downgrade, initiation, maintained or reiterated rating, with the firm, its exact timestamp, the rating and the firm's new and prior 12-month price target. Raw values, unchanged.

| | |
|---|---|
| **Grain** | one row per ticker per firm per action timestamp |
| **`ds` means** | the action date (grade_ts in America/New_York), NOT the day the job ran |
| **Primary key** | `ds, ticker, firm, grade_ts` |
| **Refresh** | daily 6:30pm ET Mon-Fri; each run replaces the partitions of the last 60 days (actions_days), so late rows still land; actions_days=0 reloads the full history |
| **Source** | Yahoo Finance via yfinance Ticker.upgrades_downgrades |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=bronze`, `refresh=daily`, `source=yfinance` |

**Watch out**

- History goes back to 2012 for many tickers, but Yahoo returns at most about 1,000 rows per ticker, so heavily covered stocks start later (AMZN in 2020).
- Rows can appear days or weeks after grade_ts; the daily run refreshes the last 60 days.
- prior_price_target = 0 and current_price_target = 0 mean no target; silver turns them into NULL.
- Targets are in dollars of their day, not split-adjusted; price_target_action = Adjusts marks a split.
- ETFs (asset_type = etf in ref.watchlist) have no analyst actions, so they have no rows.

**Joins**

- ref.watchlist ON ticker (latest ds) for company name

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `grade_ts` 🔑 | When the firm published the action (Yahoo's GradeDate). | timestamp UTC | `2026-11-12 18:17:25` |
| `firm` 🔑 | Research firm (broker) that published the action. |  | `Goldman Sachs` |
| `to_grade` | Rating after the action, as the firm words it. Empty if none. |  | `Buy` |
| `from_grade` | Rating before the action. Empty for initiations and many maintained ratings. |  | `Hold` |
| `action` | Yahoo's action code. | up, down, init, main, reit |  |
| `price_target_action` | What happened to the firm's price target. Empty when no target was published. | Raises, Lowers, Maintains, Announces, Adjusts, Removes |  |
| `current_price_target` | The firm's 12-month price target after the action; 0 = none. | USD |  |
| `prior_price_target` | The firm's previous price target; 0 = none (e.g. a new initiation). | USD |  |
| `ds` 🔑 | Action date in New York, daily partition, YYYY-MM-DD. |  | `2026-11-12` |
| `_ingest_ts` | When this row was written (UTC). Carried-forward rows keep their original value. | timestamp UTC |  |
| `_batch_id` | Id of the job run that wrote this row. Join to ops.ingest_log.batch_id. |  |  |
| `_source` | Source system that produced this row, e.g. yfinance. |  |  |

<details><summary><b>Q:</b> How many firm actions did each ticker get in the last 30 days of data?</summary>

```sql
SELECT ticker, count(*) AS actions
FROM bronze.yf_upgrades_downgrades
WHERE ds >= date_format(date_sub((SELECT max(to_date(ds)) FROM bronze.yf_upgrades_downgrades), 30), 'yyyy-MM-dd')
GROUP BY ticker
ORDER BY actions DESC
```

</details>

## `silver.analyst_consensus`

Analyst rating mix per ticker per calendar month, as seen on each snapshot: counts from strong buy to strong sell, total analysts, bullish/bearish share and a 1-5 consensus score. Resolves bronze's relative period (0m, -1m, ...) into a real rec_month.

| | |
|---|---|
| **Grain** | one row per ticker per rec_month per snapshot day |
| **`ds` means** | snapshot date, the day the job ran (America/New_York) |
| **Primary key** | `ds, ticker, period` |
| **Refresh** | daily, task silver of the signalforge_yfinance_daily job, after ingest; rebuilds every partition from the earliest changed bronze ds onward |
| **Source** | bronze.yf_recommendations |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=silver`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Compare months with rec_month, not period. The same rec_month appears in several snapshots; use the latest ds for the most recent view of it.
- consensus_score: 1 = everyone strong buy, 3 = hold, 5 = everyone strong sell (lower is more bullish).
- ETFs have no analyst coverage, so they have no rows.

**Joins**

- silver.analyst_targets ON ticker AND ds for targets on the same snapshot
- ref.watchlist ON ticker (latest ds) for company name

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `period` 🔑 | Month relative to ds as Yahoo reports it. Prefer rec_month. | 0m, -1m, -2m, -3m |  |
| `rec_month` | Calendar month the counts refer to (first day of the month), derived from ds and period. |  | `2026-11-01` |
| `strong_buy` | Analysts rating Strong Buy. | analysts |  |
| `buy` | Analysts rating Buy. | analysts |  |
| `hold` | Analysts rating Hold. | analysts |  |
| `sell` | Analysts rating Sell. | analysts |  |
| `strong_sell` | Analysts rating Strong Sell. | analysts |  |
| `total_analysts` | Sum of all five rating counts. | analysts |  |
| `bullish_pct` | Share of analysts at buy or strong buy. | ratio |  |
| `bearish_pct` | Share of analysts at sell or strong sell. | ratio |  |
| `consensus_score` | Weighted rating, 1 = strong buy ... 5 = strong sell. Lower is more bullish. | score 1-5 |  |
| `ds` 🔑 | Snapshot date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `valid_period` | `period RLIKE '^-?[0-9]+m$'` | quarantine | period must look like 0m, -1m, -2m ... so it can be turned into a calendar month. |
| `non_negative_counts` | `strong_buy >= 0 AND buy >= 0 AND hold >= 0 AND sell >= 0 AND strong_sell >= 0` | quarantine | Analyst counts cannot be negative or missing. |
| `has_analysts` | `strong_buy + buy + hold + sell + strong_sell > 0` | quarantine | A month with zero analysts carries no information. |
| `score_in_range` | `consensus_score BETWEEN 1 AND 5` | warn | The weighted score must fall between 1 and 5. |

<details><summary><b>Q:</b> Which stocks do analysts rate most bullish this month?</summary>

```sql
SELECT ticker, total_analysts, round(bullish_pct, 2) AS bullish_pct, round(consensus_score, 2) AS score
FROM silver.analyst_consensus
WHERE ds = (SELECT max(ds) FROM silver.analyst_consensus) AND period = '0m'
ORDER BY consensus_score
```

</details>

<details><summary><b>Q:</b> How has NVDA's analyst consensus moved month by month?</summary>

```sql
SELECT rec_month, total_analysts, round(bullish_pct, 2) AS bullish_pct, round(consensus_score, 2) AS score
FROM silver.analyst_consensus
WHERE ticker = 'NVDA' AND ds = (SELECT max(ds) FROM silver.analyst_consensus)
ORDER BY rec_month
```

</details>

## `silver.analyst_targets`

Analyst 12-month price targets per ticker per snapshot, with upside versus the current price, how much analysts disagree, and how the consensus moved since the previous snapshot. Built from bronze.yf_price_targets.

| | |
|---|---|
| **Grain** | one row per ticker per snapshot day |
| **`ds` means** | snapshot date, the day the job ran (America/New_York) |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily, task silver of the signalforge_yfinance_daily job, after ingest; rebuilds every partition from the earliest changed bronze ds onward |
| **Source** | bronze.yf_price_targets |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=silver`, `refresh=daily`, `source=yfinance` |

**Watch out**

- prev_* and is_changed compare with the ticker's previous snapshot within 30 days; NULL on the first snapshot.
- ETFs have no analyst targets, so they have no rows.

**Joins**

- silver.daily_prices ON ticker AND ds for the same day's close
- silver.analyst_consensus ON ticker AND ds (period = '0m') for the rating mix on the same snapshot

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `AAPL` |
| `current_price` | Price Yahoo reported together with the targets. | USD |  |
| `target_low` | Lowest analyst 12-month price target. | USD |  |
| `target_mean` | Mean analyst 12-month price target (the consensus target). | USD |  |
| `target_median` | Median analyst 12-month price target. | USD |  |
| `target_high` | Highest analyst 12-month price target. | USD |  |
| `upside_pct` | Implied upside to the consensus, target_mean / current_price - 1. 0.15 means +15%. | ratio |  |
| `target_spread_pct` | Analyst disagreement, (target_high - target_low) / target_mean. Higher = less agreement. | ratio |  |
| `prev_snapshot_ds` | ds of this ticker's previous snapshot used for the change columns. |  | `2026-11-27` |
| `prev_target_mean` | target_mean on the previous snapshot. | USD |  |
| `target_mean_chg_pct` | Change in the consensus target since the previous snapshot, target_mean / prev_target_mean - 1. | ratio |  |
| `is_changed` | True if any of low/mean/median/high moved since the previous snapshot; NULL on the first snapshot. |  |  |
| `ds` 🔑 | Snapshot date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `positive_values` | `current_price > 0 AND target_low > 0 AND target_mean > 0 AND target_median > 0 AND target_high > 0` | quarantine | All prices and targets must exist and be positive. |
| `ordered_targets` | `target_low <= target_mean AND target_mean <= target_high AND target_low <= target_median AND target_median <= target_high` | quarantine | Mean and median must sit between the lowest and highest target. |
| `plausible_upside` | `upside_pct IS NULL OR abs(upside_pct) < 2` | warn | Upside beyond +/-200% usually means a stale or mis-scaled price; kept but counted. |

<details><summary><b>Q:</b> Which stocks have the most upside to the analyst consensus today?</summary>

```sql
SELECT ticker, current_price, target_mean, round(upside_pct, 3) AS upside_pct
FROM silver.analyst_targets
WHERE ds = (SELECT max(ds) FROM silver.analyst_targets)
ORDER BY upside_pct DESC
```

</details>

<details><summary><b>Q:</b> Which consensus targets changed since the previous snapshot?</summary>

```sql
SELECT ticker, prev_snapshot_ds, prev_target_mean, target_mean, round(target_mean_chg_pct, 4) AS chg
FROM silver.analyst_targets
WHERE ds = (SELECT max(ds) FROM silver.analyst_targets) AND is_changed
ORDER BY abs(target_mean_chg_pct) DESC
```

</details>

## `silver.daily_prices`

Clean daily price bars with the derived measures most analyses need: 1-day return, opening gap, intraday range and volume versus its 20-day average. Built from bronze.yf_daily_prices; rows failing a quality rule are kept out (see quarantine.silver_rejects).

| | |
|---|---|
| **Grain** | one row per ticker per trading day |
| **`ds` means** | the trading date of the bar (exchange-local, America/New_York) |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily, task silver of the signalforge_yfinance_daily job, after ingest; rebuilds every partition from the earliest changed bronze ds onward |
| **Source** | bronze.yf_daily_prices |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=silver`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Returns use adj_close (split- and dividend-adjusted). return_1d, gap_pct and volume_vs_20d are NULL on a ticker's first day(s) of history.
- Only trading days exist; a missing day for one ticker means it was quarantined or not fetched (see quarantine.silver_rejects and ops.ingest_log).

**Joins**

- silver.analyst_targets ON ticker AND ds (targets exist only on days the job ran)
- ref.watchlist ON ticker (latest ds) for company name and asset type

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `open` | First traded price of the day, unadjusted. | USD |  |
| `high` | Highest traded price of the day, unadjusted. | USD |  |
| `low` | Lowest traded price of the day, unadjusted. | USD |  |
| `close` | Last traded price of the day, unadjusted. | USD |  |
| `adj_close` | Close adjusted for splits and dividends. Use this for returns. | USD |  |
| `volume` | Shares traded that day. | shares |  |
| `prev_adj_close` | adj_close of this ticker's previous trading day in silver. | USD |  |
| `return_1d` | 1-day return, adj_close / prev_adj_close - 1. 0.012 means +1.2%. | ratio |  |
| `gap_pct` | Opening gap versus the previous unadjusted close, open / prev close - 1. | ratio |  |
| `range_pct` | Intraday range relative to the close, (high - low) / close. A simple volatility measure. | ratio |  |
| `avg_volume_20d` | Average daily volume over the previous 20 trading days (excluding today). | shares |  |
| `volume_vs_20d` | Today's volume divided by avg_volume_20d. 2.0 means twice the usual volume. | ratio |  |
| `ds` 🔑 | Trading date of the bar, daily partition, YYYY-MM-DD. |  | `2026-11-27` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `positive_prices` | `open > 0 AND high > 0 AND low > 0 AND close > 0 AND adj_close > 0` | quarantine | Prices must exist and be positive; zero or null means a bad bar. |
| `consistent_ohlc` | `low <= least(open, close) * 1.0001 AND high >= greatest(open, close) * 0.9999` | quarantine | The low/high must bracket open and close (0.01% tolerance for rounding). |
| `non_negative_volume` | `volume >= 0` | quarantine | Volume can be zero but never negative. |
| `plausible_return` | `return_1d IS NULL OR abs(return_1d) < 0.5` | warn | A move over 50% in a day is usually a bad tick or a split missing from adj_close; kept but counted. |

<details><summary><b>Q:</b> Which stocks moved the most on the latest trading day, and on how much volume?</summary>

```sql
SELECT ticker, round(return_1d, 4) AS return_1d, round(volume_vs_20d, 2) AS volume_vs_20d
FROM silver.daily_prices
WHERE ds = (SELECT max(ds) FROM silver.daily_prices)
ORDER BY abs(return_1d) DESC
```

</details>

<details><summary><b>Q:</b> What is each stock's average daily return and volatility over the available history?</summary>

```sql
SELECT ticker, count(*) AS days, round(avg(return_1d), 4) AS avg_return_1d,
       round(stddev(return_1d), 4) AS volatility_1d
FROM silver.daily_prices
WHERE return_1d IS NOT NULL
GROUP BY ticker
ORDER BY volatility_1d DESC
```

</details>

## `silver.firm_actions`

Firm-level analyst actions, cleaned: readable action names, empty labels and zero targets as NULL, each rating mapped to the 1-5 scale of silver.analyst_consensus, and the change in the firm's own price target. Built from bronze.yf_upgrades_downgrades.

| | |
|---|---|
| **Grain** | one row per ticker per firm per action timestamp |
| **`ds` means** | the action date (action_ts in America/New_York) |
| **Primary key** | `ds, ticker, firm, action_ts` |
| **Refresh** | daily, task build_silver of the signalforge_yfinance_daily job; rebuilds from the earliest changed bronze ds onward |
| **Source** | bronze.yf_upgrades_downgrades |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=silver`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Targets are in dollars of their day, not split-adjusted: target_action = adjusts is a split, so its target_chg_pct is not an analyst change.
- Rating scores use the consensus scale (lower = more bullish); a label outside the mapping gets NULL and is counted by the known_rating rule.
- History is capped at about 1,000 actions per ticker by Yahoo; rows can arrive weeks late.

**Joins**

- silver.analyst_consensus ON ticker for the consensus rating mix (ds there is a snapshot date, not an action date)

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `action_ts` 🔑 | When the firm published the action. | timestamp UTC |  |
| `firm` 🔑 | Research firm (broker) that published the action. |  | `Goldman Sachs` |
| `action` | What the firm did with its rating. | upgrade, downgrade, initiate, maintain, reiterate |  |
| `from_rating` | Rating before the action, as the firm words it. NULL for initiations and many maintained ratings. |  | `Hold` |
| `to_rating` | Rating after the action, as the firm words it. |  | `Buy` |
| `from_rating_score` | from_rating on the 1-5 scale (1 strong buy, 2 buy, 3 hold, 4 sell, 5 strong sell). | score 1-5 |  |
| `to_rating_score` | to_rating on the 1-5 scale (1 strong buy, 2 buy, 3 hold, 4 sell, 5 strong sell). | score 1-5 |  |
| `target_action` | What happened to the firm's price target (adjusts = stock split). NULL when no target was published. | raises, lowers, maintains, announces, adjusts, removes |  |
| `price_target` | The firm's 12-month price target after the action. NULL if none. | USD |  |
| `prior_price_target` | The firm's previous price target. NULL if none. | USD |  |
| `target_chg_pct` | price_target / prior_price_target - 1. 0.1 means the firm raised its target by 10%. | ratio |  |
| `ds` 🔑 | Action date in New York, daily partition, YYYY-MM-DD. |  | `2026-11-12` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `required_fields` | `ticker IS NOT NULL AND grade_ts IS NOT NULL AND trim(firm) <> ''` | quarantine | Every action needs a ticker, a timestamp and a firm. |
| `known_action` | `lower(action) IN ('up', 'down', 'init', 'main', 'reit')` | quarantine | The action code must be one Yahoo documents. |
| `non_negative_targets` | `coalesce(current_price_target, 0) >= 0 AND coalesce(prior_price_target, 0) >= 0` | quarantine | Price targets are positive, or 0 for none. |
| `known_rating` | `to_rating IS NULL OR to_rating_score IS NOT NULL` | warn | Counts rating labels the 1-5 mapping does not know yet; add them to silver/specs.py. |
| `plausible_target_change` | `target_chg_pct IS NULL OR target_action = 'adjusts' OR abs(target_chg_pct) < 1` | warn | A firm more than doubling or halving its own target is rare; kept but counted. |
| `ds_is_action_date` | `ds = date_format(from_utc_timestamp(action_ts, 'America/New_York'), 'yyyy-MM-dd')` | fail | ds must be the New York date of action_ts. |

<details><summary><b>Q:</b> Which firms changed their NVDA price target in the latest month of data?</summary>

```sql
SELECT ds, firm, prior_price_target, price_target, round(target_chg_pct, 3) AS target_chg_pct
FROM silver.firm_actions
WHERE ticker = 'NVDA' AND target_action IN ('raises', 'lowers')
  AND ds >= date_format(date_sub((SELECT max(to_date(ds)) FROM silver.firm_actions), 30), 'yyyy-MM-dd')
ORDER BY action_ts DESC
```

</details>

<details><summary><b>Q:</b> How bullish are the ratings firms publish, on the 1-5 scale, per year?</summary>

```sql
SELECT substr(ds, 1, 4) AS year, round(avg(to_rating_score), 2) AS avg_rating_score, count(*) AS actions
FROM silver.firm_actions
GROUP BY 1
ORDER BY 1
```

</details>

## `gold.analyst_events`

News-like feed of analyst changes: every time the consensus price target is raised or cut, or the consensus rating improves or worsens, one row with the old and new value, the change and a one-line description. Answers "what changed with analysts this week?".

| | |
|---|---|
| **Grain** | one row per ticker per event type per snapshot day |
| **`ds` means** | the snapshot date the change was first seen (America/New_York) |
| **Primary key** | `ds, ticker, event_type` |
| **Refresh** | daily, task build_gold of the signalforge_yfinance_daily job; rebuilds from the earliest changed silver ds onward |
| **Source** | silver.analyst_targets (target_mean changes) and silver.analyst_consensus (current-month consensus_score changes) |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=gold`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Events exist only from the second snapshot on, because a change needs a previous value.
- change_pct for consensus_score is the relative change of the score; a negative value means more bullish.

**Joins**

- gold.ticker_daily ON ticker AND ds for the price context on that day

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `AAPL` |
| `event_type` 🔑 | What changed. | target_raised, target_cut, consensus_improved, consensus_worsened |  |
| `metric` | Which measure changed. | target_mean, consensus_score |  |
| `old_value` | Value on the previous snapshot (USD for target_mean, 1-5 score for consensus_score). |  |  |
| `new_value` | Value on this snapshot (USD for target_mean, 1-5 score for consensus_score). |  |  |
| `change_pct` | new_value / old_value - 1. | ratio |  |
| `prev_snapshot_ds` | ds of the previous snapshot the change is measured against. |  | `2026-11-27` |
| `description` | One-line human-readable summary of the event, ready to show or quote. |  | `AAPL: target raised, target mean 215.00 -> 222.00 (3.3%) since 2026-11-27` |
| `ds` 🔑 | Snapshot date the change was seen, daily partition, YYYY-MM-DD. |  | `2026-11-30` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `real_change` | `old_value IS NOT NULL AND new_value IS NOT NULL AND old_value <> new_value` | fail | An event must compare two known, different values. |
| `previous_is_earlier` | `prev_snapshot_ds < ds` | fail | The previous snapshot must be older than the event. |

<details><summary><b>Q:</b> What changed with analysts in the last 7 days?</summary>

```sql
SELECT ds, ticker, event_type, description
FROM gold.analyst_events
WHERE ds >= date_format(date_sub(current_date(), 7), 'yyyy-MM-dd')
ORDER BY ds DESC, abs(change_pct) DESC
```

</details>

<details><summary><b>Q:</b> Which stocks had their price target raised the most this month?</summary>

```sql
SELECT ticker, count(*) AS raises, round(sum(change_pct), 3) AS total_change
FROM gold.analyst_events
WHERE event_type = 'target_raised' AND ds >= date_format(trunc(current_date(), 'MM'), 'yyyy-MM-dd')
GROUP BY ticker
ORDER BY total_change DESC
```

</details>

## `gold.firm_actions`

Who said what about each stock: one row per research firm action (upgrade, downgrade, initiation, maintained or reiterated rating) with the rating, its 1-5 bucket, the firm's own price target and how it moved, and a one-line description. Answers "which firms cut NVDA's target?", "who upgraded Tesla this year?" and "what is Goldman's latest target for Apple?".

| | |
|---|---|
| **Grain** | one row per ticker per firm per action timestamp |
| **`ds` means** | the action date (action_ts in America/New_York); can be a weekend, unlike ticker_daily |
| **Primary key** | `ds, ticker, firm, action_ts` |
| **Refresh** | daily, task build_gold of the signalforge_yfinance_daily job; rebuilds from the earliest changed silver ds onward |
| **Source** | silver.firm_actions |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=gold`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Firm-level, so it does not match the consensus in gold.ticker_daily (target_mean), which Yahoo computes from a different set of analysts; don't mix the two in one number.
- Targets are in dollars of their day, not split-adjusted. target_direction = split_adjusted marks a split; its target_chg_pct is NULL.
- For a firm's current target, take its latest row with a price_target (and not removed); targets are for about 12 months after action_ts.
- History is capped at about 1,000 actions per ticker by Yahoo; rows can arrive weeks late.
- ETFs have no analyst actions, so they have no rows.

**Joins**

- ref.watchlist ON ticker (latest ds) for company name and asset type
- gold.ticker_daily ON ticker AND ds for the price on the action date (only trading days have prices)

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `action_ts` 🔑 | When the firm published the action. | timestamp UTC |  |
| `firm` 🔑 | Research firm (broker) that published the action. |  | `Goldman Sachs` |
| `action` | What the firm did with its rating. | upgrade, downgrade, initiate, maintain, reiterate |  |
| `from_rating` | Rating before the action, as the firm words it. NULL for initiations and many maintained ratings. |  | `Hold` |
| `to_rating` | Rating after the action, as the firm words it. |  | `Buy` |
| `to_rating_score` | to_rating on the 1-5 scale of the consensus (1 strong buy, 2 buy, 3 hold, 4 sell, 5 strong sell). | score 1-5 |  |
| `rating_bucket` | to_rating_score as a word, the same buckets as the consensus rating mix. | strong_buy, buy, hold, sell, strong_sell |  |
| `rating_score_chg` | to_rating_score - from_rating_score. Negative = more bullish. NULL without a from_rating. | score points |  |
| `price_target` | The firm's 12-month price target after the action. NULL if none. | USD |  |
| `prior_price_target` | The firm's previous price target. NULL if none. | USD |  |
| `target_direction` | What happened to the firm's price target, from the numbers (split_adjusted = stock split, not an opinion). | raised, cut, unchanged, new, removed, split_adjusted, none |  |
| `target_chg_pct` | price_target / prior_price_target - 1 for raised, cut and unchanged; NULL otherwise. 0.1 = +10%. | ratio |  |
| `description` | One-line human-readable summary of the action, ready to show or quote. |  | `Goldman Sachs maintains NVDA at Buy; target cut 300.00 -> 220.00 (-26.7%)` |
| `ds` 🔑 | Action date in New York, daily partition, YYYY-MM-DD. |  | `2026-11-12` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `known_direction` | `target_direction IN ('raised', 'cut', 'unchanged', 'new', 'removed', 'split_adjusted', 'none')` | fail | Every action gets a target direction. |
| `direction_matches_targets` | `(target_direction <> 'raised' OR price_target > prior_price_target) AND (target_direction <> 'cut' OR price_target < prior_price_target)` | fail | A raise must go up and a cut must go down. |
| `ds_is_action_date` | `ds = date_format(from_utc_timestamp(action_ts, 'America/New_York'), 'yyyy-MM-dd')` | fail | ds must be the New York date of action_ts. |
| `has_description` | `length(description) > 0` | fail | Every action must have a readable summary. |

<details><summary><b>Q:</b> Which firms cut NVDA's price target most recently?</summary>

```sql
SELECT ds, firm, to_rating, prior_price_target, price_target, round(target_chg_pct, 3) AS target_chg_pct
FROM gold.firm_actions
WHERE ticker = 'NVDA' AND target_direction = 'cut'
ORDER BY action_ts DESC
LIMIT 10
```

</details>

<details><summary><b>Q:</b> What is each firm's current price target for AAPL?</summary>

```sql
SELECT firm, ds AS as_of, to_rating, price_target
FROM gold.firm_actions
WHERE ticker = 'AAPL' AND price_target IS NOT NULL AND target_direction <> 'removed'
  AND ds >= date_format(date_sub((SELECT max(to_date(ds)) FROM gold.firm_actions), 365), 'yyyy-MM-dd')
QUALIFY row_number() OVER (PARTITION BY firm ORDER BY action_ts DESC) = 1
ORDER BY price_target DESC
```

</details>

<details><summary><b>Q:</b> Show the latest analyst headlines for the watchlist.</summary>

```sql
SELECT ds, ticker, description
FROM gold.firm_actions
ORDER BY action_ts DESC
LIMIT 20
```

</details>

<details><summary><b>Q:</b> Which stocks were upgraded or downgraded in the latest 30 days of data?</summary>

```sql
SELECT ticker, count_if(action = 'upgrade') AS upgrades, count_if(action = 'downgrade') AS downgrades
FROM gold.firm_actions
WHERE ds >= date_format(date_sub((SELECT max(to_date(ds)) FROM gold.firm_actions), 30), 'yyyy-MM-dd')
GROUP BY ticker
HAVING upgrades + downgrades > 0
ORDER BY upgrades - downgrades DESC
```

</details>

## `gold.market_daily`

One row per trading day for the whole watchlist: how many stocks rose or fell, average and median return, the top gainer and loser, unusual volume, average analyst upside and how many targets were raised or cut. Answers "how was the market for our names today?".

| | |
|---|---|
| **Grain** | one row per trading day |
| **`ds` means** | the trading date (America/New_York) |
| **Primary key** | `ds` |
| **Refresh** | daily, task build_gold of the signalforge_yfinance_daily job, right after gold.ticker_daily |
| **Source** | gold.ticker_daily |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=gold`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Covers the tickers in the watchlist (stocks and ETFs), not the whole market.
- On a ticker's first day of history return_1d is NULL and counts as unchanged.

**Joins**

- gold.ticker_daily ON ds for the per-stock detail behind the day

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `tickers` | Number of tickers with a row that day. | tickers |  |
| `advancers` | Tickers with a positive 1-day return. | tickers |  |
| `decliners` | Tickers with a negative 1-day return. | tickers |  |
| `unchanged` | Tickers with a zero or unknown 1-day return. | tickers |  |
| `avg_return_1d` | Average 1-day return across the tickers (equal weight). | ratio |  |
| `median_return_1d` | Median 1-day return across the tickers. | ratio |  |
| `top_gainer` | Ticker with the highest 1-day return. |  | `SMCI` |
| `top_gainer_return` | 1-day return of the top gainer. | ratio |  |
| `top_loser` | Ticker with the lowest 1-day return. |  | `RIVN` |
| `top_loser_return` | 1-day return of the top loser. | ratio |  |
| `unusual_volume_count` | Tickers trading at least twice their 20-day average volume. | tickers |  |
| `avg_upside_vs_close` | Average upside to the analyst consensus target across tickers that have one. | ratio |  |
| `targets_raised` | Tickers whose consensus target was raised that day. | tickers |  |
| `targets_cut` | Tickers whose consensus target was cut that day. | tickers |  |
| `ds` 🔑 | Trading date, daily partition, YYYY-MM-DD. |  | `2026-11-27` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `breadth_adds_up` | `advancers + decliners + unchanged = tickers` | fail | Every ticker is exactly one of advancer, decliner or unchanged. |
| `most_tickers_present` | `tickers >= 15` | warn | Fewer than 15 of the 20 watchlist tickers on a day means a partial day; kept but counted. |

<details><summary><b>Q:</b> How did the watchlist do on each of the last 10 trading days?</summary>

```sql
SELECT ds, advancers, decliners, round(avg_return_1d, 4) AS avg_return, top_gainer, top_loser
FROM gold.market_daily
ORDER BY ds DESC
LIMIT 10
```

</details>

<details><summary><b>Q:</b> On which days did the most stocks trade unusual volume?</summary>

```sql
SELECT ds, unusual_volume_count, round(avg_return_1d, 4) AS avg_return
FROM gold.market_daily
ORDER BY unusual_volume_count DESC
LIMIT 5
```

</details>

## `gold.ticker_daily`

Everything about one stock on one trading day in a single row: price and returns over 1, 5 and 20 days, volatility, unusual volume, the analyst targets and consensus as known that day, upside to the target, and flags for what changed. The default table for questions about stocks.

| | |
|---|---|
| **Grain** | one row per ticker per trading day |
| **`ds` means** | the trading date (exchange-local, America/New_York) |
| **Primary key** | `ds, ticker` |
| **Refresh** | daily, task build_gold of the signalforge_yfinance_daily job, after build_silver; rebuilds from the earliest changed silver ds onward |
| **Source** | silver.daily_prices, with silver.analyst_targets and silver.analyst_consensus joined as of each trading day |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=gold`, `refresh=daily`, `source=yfinance` |

**Watch out**

- Analyst columns are AS OF the trading day: the latest snapshot on or before ds (within 30 days), never a later one. NULL when there was no snapshot yet (e.g. before the job's first run) or for ETFs.
- target_raised / target_cut / consensus_improved / consensus_worsened are true only on the day the new snapshot arrived, so counting them over days counts changes.
- Returns use adj_close; upside_vs_close uses the unadjusted close of that day.

**Joins**

- gold.analyst_events ON ticker AND ds for the description of each change
- gold.market_daily ON ds for the whole-watchlist view of that day
- ref.watchlist ON ticker (latest ds) for company name and asset type

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `ticker` 🔑 | Exchange ticker symbol. |  | `NVDA` |
| `close` | Unadjusted closing price that day. | USD |  |
| `adj_close` | Close adjusted for splits and dividends. | USD |  |
| `volume` | Shares traded that day. | shares |  |
| `return_1d` | 1-day return on adj_close. 0.012 = +1.2%. | ratio |  |
| `return_5d` | Return over the last 5 trading days, adj_close / adj_close 5 rows earlier - 1. | ratio |  |
| `return_20d` | Return over the last 20 trading days (about one month). | ratio |  |
| `volatility_20d` | Standard deviation of the daily returns over the last 20 trading days. | ratio |  |
| `range_pct` | Intraday range relative to the close, (high - low) / close. | ratio |  |
| `volume_vs_20d` | Volume divided by its 20-day average. 2.0 = twice the usual volume. | ratio |  |
| `targets_snapshot_ds` | ds of the analyst-target snapshot used for this row (on or before ds). |  | `2026-11-30` |
| `target_low` | Lowest analyst 12-month price target as of this day. | USD |  |
| `target_mean` | Mean analyst 12-month price target (the consensus target) as of this day. | USD |  |
| `target_high` | Highest analyst 12-month price target as of this day. | USD |  |
| `upside_vs_close` | Upside from this day's close to the consensus target, target_mean / close - 1. | ratio |  |
| `target_spread_pct` | Analyst disagreement, (target_high - target_low) / target_mean. | ratio |  |
| `consensus_snapshot_ds` | ds of the recommendation snapshot used for this row (on or before ds). |  | `2026-11-30` |
| `consensus_score` | Current-month analyst consensus, 1 = strong buy ... 5 = strong sell. Lower is more bullish. | score 1-5 |  |
| `bullish_pct` | Share of analysts at buy or strong buy (current month). | ratio |  |
| `total_analysts` | Number of analysts covering the stock (current month). | analysts |  |
| `unusual_volume` | True when volume_vs_20d is at least 2. |  |  |
| `target_raised` | True on the day a new snapshot shows a higher consensus target than the previous one. |  |  |
| `target_cut` | True on the day a new snapshot shows a lower consensus target than the previous one. |  |  |
| `consensus_improved` | True on the day the consensus score fell (more bullish) versus the previous snapshot. |  |  |
| `consensus_worsened` | True on the day the consensus score rose (more bearish) versus the previous snapshot. |  |  |
| `ds` 🔑 | Trading date, daily partition, YYYY-MM-DD. |  | `2026-11-27` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

**Data quality rules**

| Rule | Check (true = good) | Action | Why |
|---|---|---|---|
| `no_lookahead_targets` | `targets_snapshot_ds IS NULL OR targets_snapshot_ds <= ds` | fail | A trading day may only use analyst targets known on or before it; anything later is look-ahead bias. |
| `no_lookahead_consensus` | `consensus_snapshot_ds IS NULL OR consensus_snapshot_ds <= ds` | fail | Same rule for the recommendation snapshot. |
| `has_price` | `adj_close > 0 AND close > 0` | fail | Every gold row must carry a valid price. |
| `plausible_return_20d` | `return_20d IS NULL OR abs(return_20d) < 1` | warn | A move over 100% in a month is rare and worth a look; kept but counted. |

<details><summary><b>Q:</b> Which stocks had unusual volume on the latest trading day, and how did they move?</summary>

```sql
SELECT ticker, round(return_1d, 4) AS return_1d, round(volume_vs_20d, 2) AS volume_vs_20d
FROM gold.ticker_daily
WHERE ds = (SELECT max(ds) FROM gold.ticker_daily) AND unusual_volume
ORDER BY volume_vs_20d DESC
```

</details>

<details><summary><b>Q:</b> Which stocks have the most upside to the analyst consensus, and how bullish are analysts on them?</summary>

```sql
SELECT ticker, close, target_mean, round(upside_vs_close, 3) AS upside, round(consensus_score, 2) AS score,
       round(bullish_pct, 2) AS bullish_pct
FROM gold.ticker_daily
WHERE ds = (SELECT max(ds) FROM gold.ticker_daily) AND upside_vs_close IS NOT NULL
ORDER BY upside_vs_close DESC
```

</details>

<details><summary><b>Q:</b> What were the best and worst performers over the last 5 trading days?</summary>

```sql
SELECT ticker, round(return_5d, 4) AS return_5d, round(volatility_20d, 4) AS volatility_20d
FROM gold.ticker_daily
WHERE ds = (SELECT max(ds) FROM gold.ticker_daily) AND return_5d IS NOT NULL
ORDER BY return_5d DESC
```

</details>

## `quarantine.silver_rejects`

Source rows that failed a silver data quality rule, one row per (row, rule), with the rule name and the full source row as JSON. Nothing is silently dropped: every row left out of silver is here with the reason.

| | |
|---|---|
| **Grain** | one row per rejected source row per failed rule |
| **`ds` means** | the ds of the rejected source row (same meaning as in the source table) |
| **Primary key** | `ds, table_name, rule, row_key` |
| **Refresh** | daily, rebuilt together with the silver partitions it belongs to |
| **Source** | the silver task (rules come from contracts/silver/*.yml) |
| **Tags** | `contains_pii=false`, `domain=data_quality`, `layer=quarantine`, `refresh=daily`, `source=signalforge` |

**Watch out**

- A row that fails two rules appears twice (once per rule).
- Rebuilt with its silver partitions, so a fixed source row disappears from here on the next run.

**Joins**

- ops.dq_results ON table_name AND rule for the counts per run
- The source bronze table ON ds AND ticker to see the row in context

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `table_name` 🔑 | Silver table the row was meant for. |  | `silver.daily_prices` |
| `rule` 🔑 | Name of the failed rule, as defined in that table's contract. |  | `consistent_ohlc` |
| `row_key` 🔑 | Identifies the source row within its ds (ticker, or ticker|period). |  | `NVDA` |
| `ticker` | Ticker of the rejected row. |  | `NVDA` |
| `source_row` | The full source row as JSON, for debugging. | JSON string |  |
| `ds` 🔑 | ds of the rejected source row, daily partition, YYYY-MM-DD. |  | `2026-11-27` |
| `_built_ts` | When the build task wrote this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the build run that wrote this row. Join to ops.dq_results.batch_id. |  |  |

<details><summary><b>Q:</b> Which rows were rejected recently, and why?</summary>

```sql
SELECT ds, table_name, rule, row_key, source_row
FROM quarantine.silver_rejects
WHERE ds >= date_format(date_sub(current_date(), 30), 'yyyy-MM-dd')
ORDER BY ds DESC, table_name, rule
```

</details>

## `ops.dq_results`

Result of every data quality rule on every silver and gold build: how many rows were checked, how many failed and whether the rule passed. Use it to watch data health over time and to explain why a silver or gold table was not written (quality gate, fail rules).

| | |
|---|---|
| **Grain** | one row per rule per table per build run |
| **`ds` means** | the run date (America/New_York) |
| **Primary key** | `batch_id, table_name, rule` |
| **Refresh** | append-only; every run of the build_silver and build_gold tasks adds rows |
| **Source** | the build_silver and build_gold tasks (rules come from contracts/silver/*.yml and contracts/gold/*.yml) |
| **Tags** | `contains_pii=false`, `domain=data_quality`, `layer=ops`, `refresh=per_run`, `source=signalforge` |

**Watch out**

- action = quarantine: failures were set aside in quarantine.silver_rejects. action = warn: rows were kept and only counted. action = fail: any failure stopped that table from being written.
- If a quarantine rule fails on more than 20% of rows, or any fail rule fails, the run stops before writing that table.
- build_silver and build_gold are separate runs with their own batch_id; for the latest state take the latest batch per table.

**Joins**

- quarantine.silver_rejects ON table_name AND rule for the rejected rows
- silver and gold tables ON batch_id = _batch_id for the rows that run built

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `run_ts` | When the build run started. | timestamp UTC |  |
| `batch_id` 🔑 | Id of the build run; equals _batch_id on the rows it built. |  |  |
| `table_name` 🔑 | Silver or gold table the rule belongs to. |  | `silver.analyst_targets` |
| `rule` 🔑 | Rule name from the table's contract. |  | `ordered_targets` |
| `action` | What happens to failing rows. | quarantine, warn, fail |  |
| `ds_from` | First ds rebuilt by this run. |  | `2026-11-21` |
| `ds_to` | Last ds rebuilt by this run. |  | `2026-11-28` |
| `checked_rows` | Rows the rule was evaluated on. | rows |  |
| `failed_rows` | Rows that failed the rule. | rows |  |
| `passed` | True when failed_rows = 0. |  |  |
| `ds` | Run date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |

<details><summary><b>Q:</b> Did every quality rule pass on the latest build of each table?</summary>

```sql
SELECT table_name, rule, action, checked_rows, failed_rows, passed
FROM ops.dq_results
QUALIFY batch_id = max_by(batch_id, run_ts) OVER (PARTITION BY table_name)
ORDER BY passed, table_name, rule
```

</details>

## `ops.genie_eval_results`

Every answer the Genie agent gave to its benchmark questions, graded by Databricks against the reference SQL in genie/space.yml. One row per question per evaluation run. Use it to track the agent's accuracy over time and to see which questions it gets wrong, and how.

| | |
|---|---|
| **Grain** | one row per benchmark question per evaluation run |
| **`ds` means** | the run date (America/New_York) |
| **Primary key** | `eval_run_id, question_id` |
| **Refresh** | append-only; every run of the signalforge_genie_benchmarks job adds rows |
| **Source** | the genie_benchmarks job (Genie benchmark evaluation API) |
| **Tags** | `contains_pii=false`, `domain=agent_quality`, `layer=ops`, `refresh=per_run`, `source=signalforge` |

**Watch out**

- Only assessment = GOOD counts as correct. BAD means Genie's result differed from the reference result; NEEDS_REVIEW means Databricks couldn't decide automatically.
- Grading compares results, not SQL text: different but equivalent SQL is GOOD.
- Both sides run on the data of the day, so a question can flip when the data changes; look at the trend, not one run.

**Joins**

- ops.genie_eval_results ON question_id across runs to follow one question over time

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `run_ts` | When the benchmark job started. | timestamp UTC |  |
| `eval_run_id` 🔑 | Id of the Genie evaluation run. |  |  |
| `space_id` | Id of the Genie space that was evaluated (differs between dev and prod). |  |  |
| `question_id` 🔑 | Id of the benchmark question, stable across runs while its text is unchanged. |  |  |
| `question` | The benchmark question as asked. |  | `Which stock had the single worst day, and when?` |
| `assessment` | Databricks' grade of Genie's answer. | GOOD, BAD, NEEDS_REVIEW |  |
| `reasons` | Why an answer was not GOOD, comma-separated. |  | `RESULT_MISSING_COLUMNS, LLM_JUDGE_INCORRECT_TABLE_OR_FIELD_USAGE` |
| `expected_sql` | Reference SQL from genie/space.yml, with the catalog filled in. |  |  |
| `genie_sql` | The SQL Genie generated for the question. |  |  |
| `ds` | Run date, daily partition, YYYY-MM-DD. |  | `2026-11-30` |

<details><summary><b>Q:</b> How accurate was the Genie agent on each run?</summary>

```sql
SELECT ds, eval_run_id, count_if(assessment = 'GOOD') AS correct, count(*) AS questions,
       round(count_if(assessment = 'GOOD') / count(*), 2) AS accuracy
FROM ops.genie_eval_results
GROUP BY ds, eval_run_id
ORDER BY min(run_ts) DESC
```

</details>

<details><summary><b>Q:</b> Which benchmark questions does Genie get wrong most often, and why?</summary>

```sql
SELECT question, count_if(assessment <> 'GOOD') AS misses, count(*) AS runs,
       max_by(reasons, run_ts) AS latest_reasons
FROM ops.genie_eval_results
GROUP BY question
HAVING misses > 0
ORDER BY misses DESC
```

</details>

## `ops.ingest_log`

Audit log of every ingest run: one row per ticker per run with its status, how many rows it produced per table, and any error. Use it to check freshness, find failing tickers and trace where a bronze row came from.

| | |
|---|---|
| **Grain** | one row per ticker per job run |
| **`ds` means** | the run date (America/New_York), i.e. the job's ds parameter |
| **Primary key** | `batch_id, ticker` |
| **Refresh** | append-only; every run of signalforge_yfinance_daily adds rows |
| **Source** | written by the ingest task itself |
| **Tags** | `contains_pii=false`, `domain=operations`, `layer=ops`, `refresh=per_run`, `source=signalforge` |

**Watch out**

- Append-only, so a ds can hold several runs; group by batch_id (or take max(run_ts)) for the latest run.
- status = ok can still carry an error note when optional analyst data was missing.

**Joins**

- Any bronze table ON batch_id = _batch_id (and ticker) to trace which run wrote a row

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `run_ts` | When the run started. | timestamp UTC |  |
| `job` | Name of the job that wrote the row. |  | `yfinance_daily` |
| `batch_id` 🔑 | Unique id of the run; equals _batch_id on the bronze rows it wrote. |  |  |
| `ticker` 🔑 | Ticker this row reports on. |  | `TSLA` |
| `status` | Outcome for this ticker. fail = prices could not be fetched after retries. | ok, fail |  |
| `price_rows` | Price rows fetched for this ticker in this run. | rows |  |
| `target_rows` | Analyst price target rows fetched (0 for ETFs). | rows |  |
| `rec_rows` | Recommendation rows fetched (0 for ETFs). | rows |  |
| `error` | Error message, or notes on missing optional data. Null when everything worked. |  |  |
| `ds` | Run date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |

<details><summary><b>Q:</b> Did the latest run succeed for every ticker?</summary>

```sql
SELECT status, count(*) AS tickers, collect_list(ticker) AS which
FROM ops.ingest_log
WHERE batch_id = (SELECT max_by(batch_id, run_ts) FROM ops.ingest_log)
GROUP BY status
```

</details>

<details><summary><b>Q:</b> Which tickers failed most often in the last 30 days?</summary>

```sql
SELECT ticker, count(*) AS failures, max(ds) AS last_failure
FROM ops.ingest_log
WHERE status = 'fail' AND ds >= date_format(date_sub(current_date(), 30), 'yyyy-MM-dd')
GROUP BY ticker
ORDER BY failures DESC
```

</details>

# Metric views

## `metrics.analyst_activity`

Analyst activity, defined once for dashboards, Genie and SQL. One source row = one analyst change (target raised or cut, consensus improved or worsened) on one snapshot day (gold.analyst_events), with company name from the watchlist.

| | |
|---|---|
| **Built on** | `gold.analyst_events`, `ref.watchlist` |
| **Refresh** | live view over gold.analyst_events |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=metrics`, `refresh=live view over gold.analyst_events`, `source=yfinance` |

**Watch out**

- Events are dated by the snapshot that saw the change (event_date), not by when the analyst published it.
- The first event needs two snapshots, so the view is empty until the second daily run.

**Can't answer**

- Which firm made a change, or when it published it: this view is the consensus; use metrics.firm_activity or gold.firm_actions.
- Changes before the job's first two daily snapshots.

**Dimensions**

| Dimension | Description | Expression | Synonyms |
|---|---|---|---|
| `event_date` | Snapshot day on which the change was seen. | `CAST(ds AS DATE)` | date, day, ds |
| `event_week` | Monday of the week the change was seen. | `CAST(DATE_TRUNC('WEEK', ds) AS DATE)` | week |
| `event_month` | First day of the month the change was seen. | `CAST(DATE_TRUNC('MONTH', ds) AS DATE)` | month |
| `ticker` | Exchange ticker symbol. | `ticker` | symbol, stock |
| `company_name` | Company name from the latest watchlist snapshot. | `company.company_name` | company, name |
| `event_type` | What changed: target_raised, target_cut, consensus_improved or consensus_worsened. | `event_type` | change, revision type |
| `metric` | Which measure changed: target_mean (USD) or consensus_score (1-5). | `metric` |  |

**Measures**

| Measure | Description | Expression | Format |
|---|---|---|---|
| `events` | Number of analyst changes selected. | `COUNT(1)` | number |
| `target_raises` | Mean price target raised. | `COUNT(1) FILTER (WHERE event_type = 'target_raised')` | number |
| `target_cuts` | Mean price target cut. | `COUNT(1) FILTER (WHERE event_type = 'target_cut')` | number |
| `net_target_revisions` | Target raises minus cuts. Positive = analysts getting more bullish on price. | `MEASURE(target_raises) - MEASURE(target_cuts)` | number |
| `consensus_upgrades` | Consensus score moved toward buy. | `COUNT(1) FILTER (WHERE event_type = 'consensus_improved')` | number |
| `consensus_downgrades` | Consensus score moved toward sell. | `COUNT(1) FILTER (WHERE event_type = 'consensus_worsened')` | number |
| `avg_change_pct` | Average relative change, new / old - 1. Group by event_type or metric to keep it meaningful. | `AVG(change_pct)` | percentage |
| `tickers_with_events` | Distinct tickers that had at least one change. | `COUNT(DISTINCT ticker)` | number |

<details><summary><b>Q:</b> Which stocks had the most net target raises this month?</summary>

```sql
SELECT ticker, MEASURE(target_raises) AS raises, MEASURE(target_cuts) AS cuts,
       MEASURE(net_target_revisions) AS net
FROM metrics.analyst_activity
WHERE event_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
GROUP BY ALL
ORDER BY net DESC
```

</details>

<details><summary><b>Q:</b> How big were the average target changes, by direction?</summary>

```sql
SELECT event_type, MEASURE(events) AS events, MEASURE(avg_change_pct) AS avg_change
FROM metrics.analyst_activity
GROUP BY ALL
```

</details>

<details><summary><b>Q:</b> Was analyst sentiment improving or worsening each week?</summary>

```sql
SELECT event_week, MEASURE(consensus_upgrades) AS upgrades, MEASURE(consensus_downgrades) AS downgrades,
       MEASURE(net_target_revisions) AS net_target_revisions
FROM metrics.analyst_activity
GROUP BY ALL
ORDER BY event_week DESC
```

</details>

<details><summary><b>Q:</b> How many stocks had any analyst change this month?</summary>

```sql
SELECT MEASURE(tickers_with_events) AS tickers, MEASURE(events) AS events
FROM metrics.analyst_activity
WHERE event_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
```

</details>

<details><summary><b>Q:</b> Which companies got consensus upgrades?</summary>

```sql
SELECT company_name, ticker, MEASURE(consensus_upgrades) AS upgrades, MEASURE(consensus_downgrades) AS downgrades
FROM metrics.analyst_activity
GROUP BY ALL
HAVING upgrades > 0
ORDER BY upgrades DESC
```

</details>

<details><summary><b>Q:</b> Which stocks had targets cut, and by how much?</summary>

```sql
SELECT ticker, MEASURE(target_cuts) AS cuts, MEASURE(avg_change_pct) AS avg_change
FROM metrics.analyst_activity
WHERE event_type = 'target_cut'
GROUP BY ALL
ORDER BY avg_change
```

</details>

## `metrics.firm_activity`

Firm-level analyst activity, defined once for dashboards, Genie and SQL. One source row = one action by one research firm on one stock (gold.firm_actions), dated by when the firm published it, with company name from the watchlist.

| | |
|---|---|
| **Built on** | `gold.firm_actions`, `ref.watchlist` |
| **Refresh** | live view over gold.firm_actions |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=metrics`, `refresh=live view over gold.firm_actions`, `source=yfinance` |

**Watch out**

- Firm-level actions, dated by when each firm published (action_date); different analysts from the consensus in metrics.analyst_activity.
- Targets are in dollars of their day (not split-adjusted); target raises, cuts and avg_target_change leave splits out.

**Can't answer**

- A firm's current target as a measure: take its latest row in gold.firm_actions instead.
- Individual analysts' names; only the research firm.
- Ratings or targets from firms Yahoo does not list, or beyond about 1,000 actions per ticker.

**Dimensions**

| Dimension | Description | Expression | Synonyms |
|---|---|---|---|
| `action_date` | New York date the firm published the action. | `CAST(ds AS DATE)` | date, day, ds |
| `action_week` | Monday of the week of the action. | `CAST(DATE_TRUNC('WEEK', ds) AS DATE)` | week |
| `action_month` | First day of the month of the action. | `CAST(DATE_TRUNC('MONTH', ds) AS DATE)` | month |
| `action_year` | Calendar year of the action. | `year(CAST(ds AS DATE))` | year |
| `ticker` | Exchange ticker symbol. | `ticker` | symbol, stock |
| `company_name` | Company name from the latest watchlist snapshot. | `company.company_name` | company, name |
| `firm` | Research firm (broker) that published the action. | `firm` | broker, bank, analyst firm, research firm |
| `action` | What the firm did with its rating: upgrade, downgrade, initiate, maintain or reiterate. | `action` | rating action |
| `rating_bucket` | Rating after the action as a bucket: strong_buy, buy, hold, sell, strong_sell. | `rating_bucket` | rating, recommendation |
| `target_direction` | What happened to the firm's price target: raised, cut, unchanged, new, removed, split_adjusted, none. | `target_direction` | target change |

**Measures**

| Measure | Description | Expression | Format |
|---|---|---|---|
| `actions` | Number of firm actions selected. | `COUNT(1)` | number |
| `upgrades` | Rating upgrades by a firm. | `COUNT(1) FILTER (WHERE action = 'upgrade')` | number |
| `downgrades` | Rating downgrades by a firm. | `COUNT(1) FILTER (WHERE action = 'downgrade')` | number |
| `net_upgrades` | Upgrades minus downgrades. Positive = firms turning more bullish. | `MEASURE(upgrades) - MEASURE(downgrades)` | number |
| `initiations` | Firms starting coverage of a stock. | `COUNT(1) FILTER (WHERE action = 'initiate')` | number |
| `target_raises` | A firm raised its own price target (splits excluded). | `COUNT(1) FILTER (WHERE target_direction = 'raised')` | number |
| `target_cuts` | A firm cut its own price target (splits excluded). | `COUNT(1) FILTER (WHERE target_direction = 'cut')` | number |
| `net_target_changes` | Target raises minus cuts by firms. Positive = firms more bullish on price. | `MEASURE(target_raises) - MEASURE(target_cuts)` | number |
| `avg_target_change` | Average change of a firm's own target, new / prior - 1, over raises, cuts and unchanged targets. | `AVG(target_chg_pct)` | percentage |
| `avg_price_target` | Average target published in the selection, in dollars of its day; filter one stock and a recent period. | `AVG(price_target)` | currency |
| `avg_rating_score` | Average rating on the 1-5 scale (1 strong buy ... 5 strong sell). Lower = more bullish. | `AVG(to_rating_score)` | number |
| `bullish_share` | Share of actions with a buy or strong buy rating, among actions with a known rating. | `try_divide(COUNT(1) FILTER (WHERE to_rating_score <= 2), COUNT(to_rating_score))` | percentage |
| `firms` | Distinct research firms in the selection. | `COUNT(DISTINCT firm)` | number |
| `tickers_covered` | Distinct tickers with at least one action in the selection. | `COUNT(DISTINCT ticker)` | number |

<details><summary><b>Q:</b> Which stocks got the most upgrades net of downgrades this year?</summary>

```sql
SELECT ticker, MEASURE(upgrades) AS upgrades, MEASURE(downgrades) AS downgrades,
       MEASURE(net_upgrades) AS net_upgrades
FROM metrics.firm_activity
WHERE action_year = (SELECT max(year(to_date(ds))) FROM gold.firm_actions)
GROUP BY ALL
ORDER BY net_upgrades DESC
```

</details>

<details><summary><b>Q:</b> Which firms are most active on the watchlist?</summary>

```sql
SELECT firm, MEASURE(actions) AS actions, MEASURE(tickers_covered) AS tickers
FROM metrics.firm_activity
GROUP BY ALL
ORDER BY actions DESC
LIMIT 10
```

</details>

<details><summary><b>Q:</b> Were firms raising or cutting price targets each month?</summary>

```sql
SELECT action_month, MEASURE(target_raises) AS raises, MEASURE(target_cuts) AS cuts,
       MEASURE(avg_target_change) AS avg_target_change
FROM metrics.firm_activity
GROUP BY ALL
ORDER BY action_month DESC
```

</details>

<details><summary><b>Q:</b> What share of firm ratings are bullish, per stock?</summary>

```sql
SELECT company_name, ticker, MEASURE(bullish_share) AS bullish_share, MEASURE(actions) AS actions
FROM metrics.firm_activity
GROUP BY ALL
ORDER BY bullish_share DESC
```

</details>

<details><summary><b>Q:</b> How many firms initiated coverage of each stock?</summary>

```sql
SELECT ticker, MEASURE(initiations) AS initiations, MEASURE(firms) AS firms
FROM metrics.firm_activity
GROUP BY ALL
ORDER BY initiations DESC
```

</details>

<details><summary><b>Q:</b> How has the average firm rating moved year by year?</summary>

```sql
SELECT action_year, MEASURE(avg_rating_score) AS avg_rating_score, MEASURE(actions) AS actions
FROM metrics.firm_activity
GROUP BY ALL
ORDER BY action_year
```

</details>

## `metrics.market_breadth`

Whole-watchlist market breadth, defined once for dashboards, Genie and SQL. One source row = one trading day (gold.market_daily). Slice by day, week, month or weekday; measures sum or average the selected days.

| | |
|---|---|
| **Built on** | `gold.market_daily` |
| **Refresh** | live view over gold.market_daily |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=metrics`, `refresh=live view over gold.market_daily`, `source=yfinance` |

**Watch out**

- Breadth covers the watchlist (about 20 stocks and ETFs), not the whole market.
- Averages are of daily values: avg_return_1d is the average of each day's equal-weight watchlist return.

**Can't answer**

- Breadth of the whole market or of an index; only the ~20-ticker watchlist.
- Per-stock detail: use metrics.stock_performance.
- Forecasts: history only.

**Dimensions**

| Dimension | Description | Expression | Synonyms |
|---|---|---|---|
| `trading_date` | Trading day (America/New_York). | `CAST(ds AS DATE)` | date, day, ds |
| `trading_week` | Monday of the trading week. | `CAST(DATE_TRUNC('WEEK', ds) AS DATE)` | week |
| `trading_month` | First day of the trading month. | `CAST(DATE_TRUNC('MONTH', ds) AS DATE)` | month |
| `weekday` | Day of the week, e.g. Monday. | `DATE_FORMAT(CAST(ds AS DATE), 'EEEE')` | day of week |

**Measures**

| Measure | Description | Expression | Format |
|---|---|---|---|
| `trading_days` | Number of trading days selected. | `COUNT(1)` | number |
| `advancers` | Ticker-days with a positive return, summed over the selected days. | `SUM(advancers)` | number |
| `decliners` | Ticker-days with a negative return, summed over the selected days. | `SUM(decliners)` | number |
| `advance_decline_ratio` | Advancers divided by decliners. Above 1 = more stocks rose than fell. NULL when nothing fell. | `try_divide(MEASURE(advancers), MEASURE(decliners))` | number |
| `avg_return_1d` | Average of each day's equal-weight watchlist return. | `AVG(avg_return_1d)` | percentage |
| `avg_median_return_1d` | Average of each day's median return, less sensitive to one big mover. | `AVG(median_return_1d)` | percentage |
| `up_day_share` | Share of selected days on which the watchlist's average return was positive. | `try_divide(COUNT(1) FILTER (WHERE avg_return_1d > 0), MEASURE(trading_days))` | percentage |
| `best_day` | Trading date with the highest average watchlist return. | `MAX_BY(ds, avg_return_1d)` |  |
| `worst_day` | Trading date with the lowest average watchlist return. | `MIN_BY(ds, avg_return_1d)` |  |
| `unusual_volume_count` | Ticker-days trading at least twice their 20-day average volume. | `SUM(unusual_volume_count)` | number |
| `targets_raised` | Analyst consensus targets raised, summed over the selected days. | `SUM(targets_raised)` | number |
| `targets_cut` | Analyst consensus targets cut, summed over the selected days. | `SUM(targets_cut)` | number |

<details><summary><b>Q:</b> How was breadth each week?</summary>

```sql
SELECT trading_week, MEASURE(trading_days) AS days, MEASURE(advance_decline_ratio) AS ad_ratio,
       MEASURE(avg_return_1d) AS avg_return
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY trading_week DESC
```

</details>

<details><summary><b>Q:</b> Which weekday is usually best for the watchlist?</summary>

```sql
SELECT weekday, MEASURE(avg_return_1d) AS avg_return, MEASURE(up_day_share) AS up_day_share
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY avg_return DESC
```

</details>

<details><summary><b>Q:</b> How many analyst targets were raised vs cut this month?</summary>

```sql
SELECT MEASURE(targets_raised) AS raised, MEASURE(targets_cut) AS cut
FROM metrics.market_breadth
WHERE trading_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
```

</details>

<details><summary><b>Q:</b> What share of days were up days each month?</summary>

```sql
SELECT trading_month, MEASURE(trading_days) AS days, MEASURE(up_day_share) AS up_day_share
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY trading_month DESC
```

</details>

<details><summary><b>Q:</b> What were the best and worst days for the watchlist each month?</summary>

```sql
SELECT trading_month, MEASURE(best_day) AS best_day, MEASURE(worst_day) AS worst_day
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY trading_month DESC
```

</details>

<details><summary><b>Q:</b> Was the average stock up each week, or did one big mover skew it?</summary>

```sql
SELECT trading_week, MEASURE(avg_return_1d) AS avg_return, MEASURE(avg_median_return_1d) AS avg_median_return
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY trading_week DESC
```

</details>

<details><summary><b>Q:</b> How much unusual volume was there each week?</summary>

```sql
SELECT trading_week, MEASURE(unusual_volume_count) AS unusual_volume_ticker_days, MEASURE(trading_days) AS days
FROM metrics.market_breadth
GROUP BY ALL
ORDER BY trading_week DESC
```

</details>

## `metrics.stock_performance`

Per-stock performance and analyst sentiment, defined once for dashboards, Genie and SQL. One source row = one ticker on one trading day (gold.ticker_daily), with company name and asset type from the watchlist. Analyst data is as of each trading day (no look-ahead).

| | |
|---|---|
| **Built on** | `gold.ticker_daily`, `ref.watchlist` |
| **Refresh** | live view over gold.ticker_daily |
| **Tags** | `contains_pii=false`, `domain=markets`, `layer=metrics`, `refresh=live view over gold.ticker_daily`, `source=yfinance` |

**Watch out**

- compounded_return chains daily returns, so group it by ticker (or company). Across several tickers it multiplies their returns together, which means nothing.
- Analyst measures cover rows that had a snapshot on or before the day (stocks, not ETFs); they are NULL before the first snapshot.
- company_name and asset_type come from the latest watchlist snapshot.

**Can't answer**

- Forecasts (will NVDA go up?): history only.
- Stocks outside the ~20-ticker watchlist.
- Intraday moves; the finest grain is one trading day.
- Whether an analyst change moved the price afterwards (no event-to-forward-return measure yet).
- Consensus data before the first daily snapshot; firm-level history is in gold.firm_actions.

**Dimensions**

| Dimension | Description | Expression | Synonyms |
|---|---|---|---|
| `trading_date` | Trading day (America/New_York) the row describes. | `CAST(ds AS DATE)` | date, day, ds |
| `trading_week` | Monday of the trading week. | `CAST(DATE_TRUNC('WEEK', ds) AS DATE)` | week |
| `trading_month` | First day of the trading month. | `CAST(DATE_TRUNC('MONTH', ds) AS DATE)` | month |
| `ticker` | Exchange ticker symbol, e.g. NVDA. | `ticker` | symbol, stock |
| `company_name` | Company or fund name from the latest watchlist snapshot. | `company.company_name` | company, name |
| `asset_type` | stock or etf. ETFs have no analyst targets or recommendations. | `company.asset_type` | type, instrument type |
| `unusual_volume` | True when the day traded at least twice its 20-day average volume. | `unusual_volume` | volume spike |
| `has_analyst_coverage` | True when an analyst-target snapshot existed on or before the day. | `targets_snapshot_ds IS NOT NULL` |  |

**Measures**

| Measure | Description | Expression | Format |
|---|---|---|---|
| `ticker_days` | Number of ticker × trading-day rows selected. | `COUNT(1)` | number |
| `tickers` | Number of distinct tickers selected. | `COUNT(DISTINCT ticker)` | number |
| `avg_return_1d` | Average 1-day return (equal weight across the selected rows). | `AVG(return_1d)` | percentage |
| `median_return_1d` | Median 1-day return of the selected rows. | `MEDIAN(return_1d)` | percentage |
| `compounded_return` | Daily returns chained over the selected days, e.g. the return over a month. Group by ticker. | `EXP(SUM(LN(1 + return_1d))) - 1` | percentage |
| `up_days` | Rows with a positive 1-day return. | `COUNT(1) FILTER (WHERE return_1d > 0)` | number |
| `win_rate` | Share of days with a positive return, among days that have a return. | `try_divide(MEASURE(up_days), COUNT(return_1d))` | percentage |
| `best_day_return` | Highest 1-day return among the selected rows. | `MAX(return_1d)` | percentage |
| `worst_day_return` | Lowest 1-day return among the selected rows. | `MIN(return_1d)` | percentage |
| `avg_volatility_20d` | Average of the 20-day standard deviation of daily returns. | `AVG(volatility_20d)` | percentage |
| `unusual_volume_days` | Rows trading at least twice their 20-day average volume. | `COUNT(1) FILTER (WHERE unusual_volume)` | number |
| `last_close` | Unadjusted close on the latest selected day. Meaningful per ticker. | `MAX_BY(close, ds)` | currency |
| `avg_upside_vs_close` | Average upside from the close to the analyst mean target, as known that day. | `AVG(upside_vs_close)` | percentage |
| `avg_consensus_score` | Average analyst consensus, 1 = strong sell ... 5 = strong buy, as known that day. | `AVG(consensus_score)` | number |
| `target_raises` | Days on which the analyst mean target was raised. | `COUNT(1) FILTER (WHERE target_raised)` | number |
| `target_cuts` | Days on which the analyst mean target was cut. | `COUNT(1) FILTER (WHERE target_cut)` | number |

<details><summary><b>Q:</b> Which stocks did best over the last 5 trading days?</summary>

```sql
SELECT ticker, MEASURE(compounded_return) AS compounded_return, MEASURE(win_rate) AS win_rate
FROM metrics.stock_performance
WHERE trading_date > (SELECT max(CAST(ds AS DATE)) - INTERVAL 7 DAYS FROM gold.ticker_daily)
GROUP BY ALL
ORDER BY compounded_return DESC
```

</details>

<details><summary><b>Q:</b> How volatile were stocks vs ETFs this month?</summary>

```sql
SELECT asset_type, MEASURE(avg_volatility_20d) AS avg_volatility_20d, MEASURE(avg_return_1d) AS avg_return_1d
FROM metrics.stock_performance
WHERE trading_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
GROUP BY ALL
```

</details>

<details><summary><b>Q:</b> Which stocks have the most upside to the analyst target right now?</summary>

```sql
SELECT ticker, company_name, MEASURE(last_close) AS last_close, MEASURE(avg_upside_vs_close) AS upside
FROM metrics.stock_performance
WHERE trading_date = (SELECT max(CAST(ds AS DATE)) FROM gold.ticker_daily) AND has_analyst_coverage
GROUP BY ALL
ORDER BY upside DESC
```

</details>

<details><summary><b>Q:</b> How many analyst target raises and cuts were there per stock this month?</summary>

```sql
SELECT ticker, MEASURE(target_raises) AS raises, MEASURE(target_cuts) AS cuts
FROM metrics.stock_performance
WHERE trading_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
GROUP BY ALL
HAVING raises + cuts > 0
```

</details>

<details><summary><b>Q:</b> How often does each stock close up?</summary>

```sql
SELECT ticker, MEASURE(win_rate) AS win_rate, MEASURE(up_days) AS up_days, MEASURE(ticker_days) AS days
FROM metrics.stock_performance
GROUP BY ALL
ORDER BY win_rate DESC
```

</details>

<details><summary><b>Q:</b> What was each stock's best and worst day this month?</summary>

```sql
SELECT ticker, MEASURE(best_day_return) AS best_day, MEASURE(worst_day_return) AS worst_day
FROM metrics.stock_performance
WHERE trading_month = CAST(DATE_TRUNC('MONTH', current_date()) AS DATE)
GROUP BY ALL
ORDER BY best_day DESC
```

</details>

<details><summary><b>Q:</b> Which stocks keep trading unusual volume?</summary>

```sql
SELECT ticker, MEASURE(unusual_volume_days) AS unusual_volume_days, MEASURE(ticker_days) AS days
FROM metrics.stock_performance
GROUP BY ALL
HAVING unusual_volume_days > 0
ORDER BY unusual_volume_days DESC
```

</details>

<details><summary><b>Q:</b> Which stocks do analysts rate highest right now?</summary>

```sql
SELECT ticker, company_name, MEASURE(avg_consensus_score) AS consensus_score, MEASURE(avg_upside_vs_close) AS upside
FROM metrics.stock_performance
WHERE trading_date = (SELECT max(CAST(ds AS DATE)) FROM gold.ticker_daily) AND has_analyst_coverage
GROUP BY ALL
ORDER BY consensus_score DESC
```

</details>

<details><summary><b>Q:</b> Do stocks do better or worse on unusual-volume days?</summary>

```sql
SELECT unusual_volume, MEASURE(ticker_days) AS days, MEASURE(avg_return_1d) AS avg_return,
       MEASURE(win_rate) AS win_rate
FROM metrics.stock_performance
WHERE asset_type = 'stock'
GROUP BY ALL
```

</details>
