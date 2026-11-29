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
# MAGIC | ops | `ops.ingest_log` | ticker × run | run date |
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
  UNION ALL SELECT 'ingest_log', max(ds), count(DISTINCT ds), count(*) FROM ops.ingest_log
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
# MAGIC ## 4. A worked analysis: price vs analyst consensus
# MAGIC Join prices and targets on the **same `ds`**: targets are snapshots taken the day the job
# MAGIC ran, prices are keyed by trading date. Use the latest snapshot and the last close on or
# MAGIC before it.

# COMMAND ----------

display(spark.sql("""
  WITH t AS (
    SELECT * FROM bronze.yf_price_targets WHERE ds = (SELECT max(ds) FROM bronze.yf_price_targets)
  ),
  p AS (
    SELECT ticker, adj_close, ds AS price_ds FROM bronze.yf_daily_prices
    WHERE ds <= (SELECT max(ds) FROM t)
    QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY ds DESC) = 1
  ),
  r AS (
    SELECT ticker, round((strong_buy + buy) / (strong_buy + buy + hold + sell + strong_sell), 2) AS pct_bullish
    FROM bronze.yf_recommendations
    WHERE ds = (SELECT max(ds) FROM bronze.yf_recommendations) AND period = '0m'
  )
  SELECT t.ticker, p.price_ds, p.adj_close AS last_close, t.target_mean,
         round(t.target_mean / p.adj_close - 1, 3) AS upside_pct, r.pct_bullish
  FROM t JOIN p USING (ticker) LEFT JOIN r USING (ticker)
  ORDER BY upside_pct DESC
"""))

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
# MAGIC - **Lineage:** every bronze row's `_batch_id` joins to `ops.ingest_log.batch_id`.
