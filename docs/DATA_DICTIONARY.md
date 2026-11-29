# Data dictionary

<!-- Generated from contracts/ by `uv run python src/signalforge/metadata/dictionary.py`. Do not edit by hand. -->

Every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). The same descriptions, tags and primary keys are applied to Unity Catalog by the `setup` job, so Genie and other agents see exactly what is written here.

| Table | Grain | `ds` means |
|---|---|---|
| [`ref.watchlist`](#refwatchlist) | one row per ticker per snapshot day | snapshot date (America/New_York) the watchlist was loaded |
| [`bronze.yf_daily_prices`](#bronzeyf_daily_prices) | one row per ticker per trading day | the trading date of the bar (exchange-local, America/New_York), NOT the date the job ran |
| [`bronze.yf_price_targets`](#bronzeyf_price_targets) | one row per ticker per snapshot day | snapshot date, the day the job ran (America/New_York), NOT a trading or rating date |
| [`bronze.yf_recommendations`](#bronzeyf_recommendations) | one row per ticker per period per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`silver.analyst_consensus`](#silveranalyst_consensus) | one row per ticker per rec_month per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`silver.analyst_targets`](#silveranalyst_targets) | one row per ticker per snapshot day | snapshot date, the day the job ran (America/New_York) |
| [`silver.daily_prices`](#silverdaily_prices) | one row per ticker per trading day | the trading date of the bar (exchange-local, America/New_York) |
| [`quarantine.silver_rejects`](#quarantinesilver_rejects) | one row per rejected source row per failed rule | the ds of the rejected source row (same meaning as in the source table) |
| [`ops.dq_results`](#opsdq_results) | one row per rule per silver table per run | the run date (America/New_York) |
| [`ops.ingest_log`](#opsingest_log) | one row per ticker per job run | the run date (America/New_York), i.e. the job's ds parameter |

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
| `_built_ts` | When the silver job built this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the silver job run that built this row. Join to ops.dq_results.batch_id. |  |  |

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
| `_built_ts` | When the silver job built this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the silver job run that built this row. Join to ops.dq_results.batch_id. |  |  |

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
| `_built_ts` | When the silver job built this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the silver job run that built this row. Join to ops.dq_results.batch_id. |  |  |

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
| `_built_ts` | When the silver job built this row (UTC). | timestamp UTC |  |
| `_batch_id` | Id of the silver job run that built this row. Join to ops.dq_results.batch_id. |  |  |

<details><summary><b>Q:</b> Which rows were rejected recently, and why?</summary>

```sql
SELECT ds, table_name, rule, row_key, source_row
FROM quarantine.silver_rejects
WHERE ds >= date_format(date_sub(current_date(), 30), 'yyyy-MM-dd')
ORDER BY ds DESC, table_name, rule
```

</details>

## `ops.dq_results`

Result of every data quality rule on every silver run: how many rows were checked, how many failed and whether the rule passed. Use it to watch data health over time and to explain why a silver table was not written (quality gate).

| | |
|---|---|
| **Grain** | one row per rule per silver table per run |
| **`ds` means** | the run date (America/New_York) |
| **Primary key** | `batch_id, table_name, rule` |
| **Refresh** | append-only; every run of the silver task adds rows |
| **Source** | the silver task (rules come from contracts/silver/*.yml) |
| **Tags** | `contains_pii=false`, `domain=data_quality`, `layer=ops`, `refresh=per_run`, `source=signalforge` |

**Watch out**

- action = quarantine: failures were set aside in quarantine.silver_rejects. action = warn: rows were kept and only counted.
- If a quarantine rule fails on more than 20% of rows, the run stops before writing that table.

**Joins**

- quarantine.silver_rejects ON table_name AND rule for the rejected rows
- silver tables ON batch_id = _batch_id for the rows that run built

| Column | Description | Unit / values | Example |
|---|---|---|---|
| `run_ts` | When the silver run started. | timestamp UTC |  |
| `batch_id` 🔑 | Id of the silver run; equals _batch_id on the rows it built. |  |  |
| `table_name` 🔑 | Silver table the rule belongs to. |  | `silver.analyst_targets` |
| `rule` 🔑 | Rule name from the table's contract. |  | `ordered_targets` |
| `action` | What happens to failing rows. | quarantine, warn |  |
| `ds_from` | First ds rebuilt by this run. |  | `2026-11-21` |
| `ds_to` | Last ds rebuilt by this run. |  | `2026-11-28` |
| `checked_rows` | Rows the rule was evaluated on. | rows |  |
| `failed_rows` | Rows that failed the rule. | rows |  |
| `passed` | True when failed_rows = 0. |  |  |
| `ds` | Run date, daily partition, YYYY-MM-DD. |  | `2026-11-28` |

<details><summary><b>Q:</b> Did every quality rule pass on the latest run?</summary>

```sql
SELECT table_name, rule, action, checked_rows, failed_rows, passed
FROM ops.dq_results
WHERE batch_id = (SELECT max_by(batch_id, run_ts) FROM ops.dq_results)
ORDER BY passed, table_name, rule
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
