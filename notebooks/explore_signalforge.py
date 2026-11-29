# Databricks notebook source
# MAGIC %md
# MAGIC # SignalForge: start here
# MAGIC
# MAGIC How to use and analyze the SignalForge tables, for people **and agents**.
# MAGIC Every table, column, unit, key and caveat is described in Unity Catalog (from
# MAGIC `contracts/` in the repo); this notebook shows how the pieces fit and runs the
# MAGIC example questions straight from those contracts.
# MAGIC
# MAGIC | Layer | Table | Grain | `ds` means |
# MAGIC |---|---|---|---|
# MAGIC | ref | `ref.watchlist` | ticker × snapshot day | snapshot date |
# MAGIC | bronze | `bronze.yf_daily_prices` | ticker × trading day | **trading date** |
# MAGIC | bronze | `bronze.yf_price_targets` | ticker × snapshot day | snapshot date (day the job ran) |
# MAGIC | bronze | `bronze.yf_recommendations` | ticker × period × snapshot day | snapshot date |
# MAGIC | silver | `silver.daily_prices` | ticker × trading day | **trading date** |
# MAGIC | silver | `silver.analyst_targets` | ticker × snapshot day | snapshot date |
# MAGIC | silver | `silver.analyst_consensus` | ticker × month × snapshot day | snapshot date |
# MAGIC | gold | `gold.ticker_daily` | ticker × trading day | **trading date** |
# MAGIC | gold | `gold.analyst_events` | ticker × change × snapshot day | snapshot date |
# MAGIC | gold | `gold.market_daily` | trading day | **trading date** |
# MAGIC | quarantine | `quarantine.silver_rejects` | rejected row × rule | ds of the rejected row |
# MAGIC | ops | `ops.ingest_log` | ticker × run | run date |
# MAGIC | ops | `ops.dq_results` | rule × table × run | run date |
# MAGIC
# MAGIC **Start from gold**: one table per question, keyed by trading date, analyst data joined
# MAGIC as of each day (no look-ahead). Silver has the cleaned detail; bronze is the raw record.
# MAGIC
# MAGIC Full reference: `docs/DATA_DICTIONARY.md`.

# COMMAND ----------

# MAGIC %pip install pyyaml==6.0.2 --quiet

# COMMAND ----------

dbutils.widgets.dropdown("catalog", "signalforge_prod", ["signalforge_prod", "signalforge_dev"], "Catalog")
CATALOG = dbutils.widgets.get("catalog")
spark.sql(f"USE CATALOG {CATALOG}")
print(f"using catalog {CATALOG}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. What the catalog says about itself
# MAGIC The same metadata an agent (e.g. Genie) reads: table descriptions, column comments with
# MAGIC units, tags and primary keys.

# COMMAND ----------

display(spark.sql("""
  SELECT table_schema || '.' || table_name AS table_name, comment
  FROM information_schema.tables
  WHERE table_schema IN ('ref', 'bronze', 'silver', 'gold', 'ops')
  ORDER BY 1
"""))

# COMMAND ----------

display(spark.sql("""
  SELECT c.table_schema || '.' || c.table_name AS table_name, c.column_name, c.data_type, c.comment,
         t.tag_value AS unit
  FROM information_schema.columns c
  LEFT JOIN information_schema.column_tags t
    ON t.schema_name = c.table_schema AND t.table_name = c.table_name
   AND t.column_name = c.column_name AND t.tag_name = 'unit'
  WHERE c.table_schema IN ('ref', 'bronze', 'silver', 'gold', 'ops')
  ORDER BY 1, c.ordinal_position
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Is the data fresh and complete?
# MAGIC Check this first. Prices should have one row per active ticker per trading day; analyst
# MAGIC tables have no rows for ETFs.

# COMMAND ----------

display(spark.sql("""
  SELECT 'yf_daily_prices' AS table_name, max(ds) AS latest_ds, count(DISTINCT ds) AS days,
         count(*) AS rows FROM bronze.yf_daily_prices
  UNION ALL SELECT 'yf_price_targets', max(ds), count(DISTINCT ds), count(*) FROM bronze.yf_price_targets
  UNION ALL SELECT 'yf_recommendations', max(ds), count(DISTINCT ds), count(*) FROM bronze.yf_recommendations
  UNION ALL SELECT 'silver.daily_prices', max(ds), count(DISTINCT ds), count(*) FROM silver.daily_prices
  UNION ALL SELECT 'silver.analyst_targets', max(ds), count(DISTINCT ds), count(*) FROM silver.analyst_targets
  UNION ALL SELECT 'silver.analyst_consensus', max(ds), count(DISTINCT ds), count(*) FROM silver.analyst_consensus
  UNION ALL SELECT 'gold.ticker_daily', max(ds), count(DISTINCT ds), count(*) FROM gold.ticker_daily
  UNION ALL SELECT 'gold.analyst_events', max(ds), count(DISTINCT ds), count(*) FROM gold.analyst_events
  UNION ALL SELECT 'gold.market_daily', max(ds), count(DISTINCT ds), count(*) FROM gold.market_daily
  UNION ALL SELECT 'ingest_log', max(ds), count(DISTINCT ds), count(*) FROM ops.ingest_log
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ### Data quality on the latest silver run
# MAGIC Every rule from the contracts, with checked/failed counts; rejected rows are in `quarantine.silver_rejects`.

# COMMAND ----------

display(spark.sql("""
  SELECT table_name, rule, action, checked_rows, failed_rows, passed
  FROM ops.dq_results
  WHERE batch_id = (SELECT max_by(batch_id, run_ts) FROM ops.dq_results)
  ORDER BY passed, table_name, rule
"""))

# COMMAND ----------

display(spark.sql("""
  SELECT p.ds, count(*) AS tickers_with_prices,
         (SELECT count(*) FROM ref.watchlist
          WHERE ds = (SELECT max(ds) FROM ref.watchlist) AND is_active) AS active_tickers
  FROM bronze.yf_daily_prices p
  GROUP BY p.ds ORDER BY p.ds DESC
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. Example questions (run straight from the contracts)
# MAGIC Each table's contract carries example questions with SQL. They are the same examples the
# MAGIC Genie agent will learn from, and CI keeps them next to the column descriptions.

# COMMAND ----------

import os
from pathlib import Path

import yaml

contracts_dir = Path(os.getcwd()).parent / "contracts"
for path in sorted(contracts_dir.glob("*/*.yml")):
    contract = yaml.safe_load(path.read_text())
    for q in contract.get("example_questions", []):
        print(f"\n### {contract['table']}: {q['question']}")
        display(spark.sql(q["sql"]))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. A worked analysis from gold
# MAGIC The latest trading day for every stock, with analyst data as known that day, and the
# MAGIC whole-watchlist summary for the last days. No joins needed: gold already did them, as of each day.

# COMMAND ----------

display(spark.sql("""
  SELECT ticker, ds, round(return_1d, 4) AS return_1d, round(return_5d, 4) AS return_5d,
         round(volatility_20d, 4) AS volatility_20d, unusual_volume,
         targets_snapshot_ds, round(upside_vs_close, 3) AS upside, round(consensus_score, 2) AS score
  FROM gold.ticker_daily
  WHERE ds = (SELECT max(ds) FROM gold.ticker_daily)
  ORDER BY return_5d DESC
"""))

# COMMAND ----------

display(spark.sql("SELECT * EXCEPT (_built_ts, _batch_id) FROM gold.market_daily ORDER BY ds DESC LIMIT 10"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5. Pitfalls (read before analyzing)
# MAGIC - **`ds` differs by table.** Prices: trading date. Targets/recommendations: the day the job ran. Log: run date.
# MAGIC - **Use `adj_close`**, not `close`, for returns across days (splits and dividends).
# MAGIC - **`period` is relative to `ds`** in `yf_recommendations` (`0m` = month of `ds`). Convert with
# MAGIC   `add_months(trunc(to_date(ds), 'MM'), cast(replace(period, 'm', '') AS INT))` before comparing snapshots.
# MAGIC - **ETFs (SPY, QQQ) have no analyst data.** Missing rows there are expected, not a failure.
# MAGIC - **Analyst tables can't be backfilled**: history starts the first day the job ran.
# MAGIC - **`ops.ingest_log` is append-only**: a `ds` may hold several runs; use the latest `batch_id`.
# MAGIC - **Lineage:** every bronze row's `_batch_id` joins to `ops.ingest_log.batch_id`; every silver row's to `ops.dq_results.batch_id`.
# MAGIC - **Missing silver rows** were either quarantined (`quarantine.silver_rejects`, with the rule) or never fetched (`ops.ingest_log`).
# MAGIC - **Compare consensus months with `rec_month`**, not `period`.
# MAGIC - **Gold analyst columns are as of the trading day**; they are NULL until a snapshot exists on or before
# MAGIC   that day (e.g. the first backfill's snapshot was taken on a Saturday, after the last trading day).
# MAGIC - **`gold.analyst_events` needs two snapshots** before the first change can appear.
