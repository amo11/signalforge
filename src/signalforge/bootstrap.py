"""Idempotent setup, shared by every source job.

Creates the catalog, schemas, landing volume, the shared ref/ops tables, today's watchlist
snapshot, and then the tables owned by each source named in --sources.

Convention: every table is partitioned daily on ds (STRING 'YYYY-MM-DD').
"""
import argparse
import sys

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--seeds_path", required=True)      # folder holding watchlist.csv
p.add_argument("--sources", default="")            # comma-separated, e.g. "yfinance"; empty = all
p.add_argument("--ds", default="")                 # snapshot date; default = today in New York
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge import sources  # noqa: E402
from signalforge.common.ds import resolve_ds  # noqa: E402

spark = SparkSession.builder.getOrCreate()
c = args.catalog
ds = resolve_ds(args.ds)
wanted = [s.strip() for s in args.sources.split(",") if s.strip()] or sources.available()

spark.sql(f"CREATE CATALOG IF NOT EXISTS {c}")
for s in ["ref", "bronze", "silver", "gold", "quarantine", "ops"]:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {c}.{s}")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {c}.bronze.landing COMMENT 'Raw files from the live producer'")

SHARED_DDL = [
f"""CREATE TABLE IF NOT EXISTS {c}.ref.watchlist (
  ticker STRING NOT NULL COMMENT 'Exchange ticker symbol, e.g. TSLA',
  company_name STRING COMMENT 'Company or fund name',
  asset_type STRING COMMENT 'stock or etf',
  requires_cashtag BOOLEAN COMMENT 'True if the ticker is a common word and only counts as $TICKER',
  is_active BOOLEAN COMMENT 'False = stop tracking without deleting',
  _loaded_at TIMESTAMP,
  ds STRING NOT NULL COMMENT 'Snapshot date, daily partition, YYYY-MM-DD'
) PARTITIONED BY (ds)
COMMENT 'Daily snapshot of the tickers SignalForge tracks (from seeds/watchlist.csv). Read the latest ds.'""",

f"""CREATE TABLE IF NOT EXISTS {c}.ops.ingest_log (
  run_ts TIMESTAMP, job STRING, batch_id STRING, ticker STRING,
  status STRING COMMENT 'ok or fail',
  price_rows INT, target_rows INT, rec_rows INT,
  error STRING,
  ds STRING NOT NULL COMMENT 'Run date, daily partition, YYYY-MM-DD'
) PARTITIONED BY (ds)
COMMENT 'Per-entity outcome of every ingest run, across all sources'""",
]
for stmt in SHARED_DDL:
    spark.sql(stmt)

for name in wanted:
    for stmt in sources.tables_module(name).ddl(c):
        spark.sql(stmt)
    print(f"source tables ready: {name}")

# Today's watchlist snapshot: replace only this ds partition, so re-runs are idempotent.
(spark.read.option("header", True).option("inferSchema", True)
      .csv(f"{args.seeds_path}/watchlist.csv").createOrReplaceTempView("seed_watchlist"))
spark.sql(f"""
INSERT INTO {c}.ref.watchlist REPLACE WHERE ds = '{ds}'
SELECT upper(trim(ticker)) AS ticker, company_name, asset_type,
       CAST(requires_cashtag AS BOOLEAN) AS requires_cashtag,
       CAST(is_active AS BOOLEAN) AS is_active, current_timestamp() AS _loaded_at,
       '{ds}' AS ds
FROM seed_watchlist
""")
n = spark.table(f"{c}.ref.watchlist").where(f"ds = '{ds}'").count()
print(f"bootstrap complete: {n} tickers in watchlist for ds={ds}; sources={wanted}")
