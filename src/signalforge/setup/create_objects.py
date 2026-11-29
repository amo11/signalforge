"""One-time setup: create every Unity Catalog object SignalForge needs.

Run once per environment (and again after adding a source or a table). It is idempotent
(everything is CREATE ... IF NOT EXISTS), so re-running it is harmless. Daily jobs never
create objects; they fail fast and point here if something is missing.

Creates: the catalog, the schemas, the landing volume, the shared ref/ops tables, and the
tables owned by each source in --sources (default: all sources). Then grants read-only
access on the catalog to --readers, so people can query a catalog the deploy identity owns.

Convention: every table is partitioned daily on ds (STRING 'YYYY-MM-DD').
"""
import argparse
import sys

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--sources", default="")            # comma-separated, e.g. "yfinance"; empty = all
p.add_argument("--readers", default="")            # comma-separated principals to get read-only access
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge import sources  # noqa: E402
from signalforge.setup.grants import READ_PRIVILEGES, parse_principals, read_grants  # noqa: E402

spark = SparkSession.builder.getOrCreate()
c = args.catalog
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
COMMENT 'Per-entity outcome of every ingest run, across all sources (append-only)'""",
]
for stmt in SHARED_DDL:
    spark.sql(stmt)
print("shared objects ready: catalog, schemas, landing volume, ref.watchlist, ops.ingest_log")

for name in wanted:
    for stmt in sources.tables_module(name).ddl(c):
        spark.sql(stmt)
    print(f"source tables ready: {name}")

readers = parse_principals(args.readers)
for stmt in read_grants(c, readers):
    spark.sql(stmt)
if readers:
    print(f"read-only access ({READ_PRIVILEGES}) granted on {c} to {readers}")

print(f"setup complete for catalog {c}; sources={wanted}")
