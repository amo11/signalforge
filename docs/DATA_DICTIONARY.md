# Data dictionary

<!-- Generated from contracts/ by `uv run python src/signalforge/metadata/dictionary.py`. Do not edit by hand. -->

Every table is partitioned daily on `ds` (STRING `YYYY-MM-DD`). The same descriptions, tags and primary keys are applied to Unity Catalog by the `setup` job, so Genie and other agents see exactly what is written here.

| Table | Grain | `ds` means |
|---|---|---|
| [`ref.watchlist`](#refwatchlist) | one row per ticker per snapshot day | snapshot date (America/New_York) the watchlist was loaded |
| [`bronze.yf_daily_prices`](#bronzeyf_daily_prices) | one row per ticker per trading day | the trading date of the bar (exchange-local, America/New_York), NOT the date the job ran |
| [`bronze.yf_price_targets`](#bronzeyf_price_targets) | one row per ticker per snapshot day | snapshot date, the day the job ran (America/New_York), NOT a trading or rating date |
| [`bronze.yf_recommendations`](#bronzeyf_recommendations) | one row per ticker per period per snapshot day | snapshot date, the day the job ran (America/New_York) |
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
