"""Daily task: snapshot seeds/watchlist.csv into ref.watchlist for one ds.

Rewrites only that ds partition (INSERT ... REPLACE WHERE ds = ...), so a re-run replaces
the day's snapshot instead of duplicating it. Tables come from the one-time setup job.
"""
import argparse
import sys

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--seeds_path", required=True)      # folder holding watchlist.csv
p.add_argument("--ds", default="")                 # snapshot date; default = today in New York
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge.common.ds import resolve_ds  # noqa: E402

spark = SparkSession.builder.getOrCreate()
table = f"{args.catalog}.ref.watchlist"
ds = resolve_ds(args.ds)

if not spark.catalog.tableExists(table):
    raise RuntimeError(f"{table} does not exist; run the one-time setup job first")

(spark.read.option("header", True).option("inferSchema", True)
      .csv(f"{args.seeds_path}/watchlist.csv").createOrReplaceTempView("seed_watchlist"))
spark.sql(f"""
INSERT INTO {table} REPLACE WHERE ds = '{ds}'
SELECT upper(trim(ticker)) AS ticker, company_name, asset_type,
       CAST(requires_cashtag AS BOOLEAN) AS requires_cashtag,
       CAST(is_active AS BOOLEAN) AS is_active, current_timestamp() AS _loaded_at,
       '{ds}' AS ds
FROM seed_watchlist
""")
n = spark.table(table).where(f"ds = '{ds}'").count()
if n == 0:
    raise RuntimeError(f"watchlist snapshot for ds={ds} is empty; check seeds/watchlist.csv")
print(f"watchlist snapshot: {n} tickers for ds={ds}")
