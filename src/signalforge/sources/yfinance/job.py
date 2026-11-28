"""Lakeflow Job entry point for the yfinance source.

Pulls daily prices, analyst price targets and recommendations for the active watchlist and
MERGEs them into bronze tables partitioned on ds. Safe to re-run for any ds.
"""
import argparse
import sys

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--period", default="5d")           # use 2y for the first backfill
p.add_argument("--ds", default="")                 # snapshot date; default = today in New York
p.add_argument("--max_fail_pct", type=float, default=20.0)
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession, functions as F  # noqa: E402
from signalforge.common.ds import resolve_ds  # noqa: E402
from signalforge.common.spark_io import RunContext  # noqa: E402
from signalforge.sources.yfinance.fetch import fetch_all  # noqa: E402

spark = SparkSession.builder.getOrCreate()
run = RunContext(spark=spark, catalog=args.catalog, source="yfinance", ds=resolve_ds(args.ds))

wl = spark.table(f"{run.catalog}.ref.watchlist")
latest = wl.agg(F.max("ds")).first()[0]
tickers = [r.ticker for r in wl.where((F.col("ds") == latest) & F.col("is_active")).collect()]
if not tickers:
    raise RuntimeError(f"No active tickers in {run.catalog}.ref.watchlist (latest ds={latest}); run bootstrap first")
print(f"fetching {len(tickers)} tickers (watchlist ds={latest}), period={args.period}, ds={run.ds}, batch={run.batch_id}")

res = fetch_all(tickers, period=args.period, ds=run.ds)
prices, targets, recs = res.frames()
run.merge(prices, "bronze.yf_daily_prices", ["ds", "ticker"])
run.merge(targets, "bronze.yf_price_targets", ["ds", "ticker"])
run.merge(recs, "bronze.yf_recommendations", ["ds", "ticker", "period"])
run.write_ingest_log("yfinance_daily", res.log)

failed = [r["ticker"] for r in res.log if r["status"] == "fail"]
fail_pct = 100.0 * len(failed) / max(len(tickers), 1)
print(f"done: {len(tickers) - len(failed)} ok, {len(failed)} failed {failed}")
if fail_pct > args.max_fail_pct:
    raise RuntimeError(f"{fail_pct:.0f}% of tickers failed (limit {args.max_fail_pct}%): {failed}")
