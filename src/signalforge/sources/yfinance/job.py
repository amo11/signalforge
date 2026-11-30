"""Lakeflow Job entry point for the yfinance source.

Pulls daily prices, analyst price targets, recommendations and firm-level analyst actions for the
active watchlist and rewrites the matching ds partitions of the bronze tables (INSERT ... REPLACE
WHERE ds IN ...). Each partition ends up holding exactly that run's rows, so re-runs and backfills
are safe. Firm actions come with their whole history on every call; the run keeps the last
--actions_days days (late rows still land), and --actions_days 0 loads all of it.
"""
import argparse
import sys

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--period", default="5d")           # price window; each trading day in it is one ds partition
p.add_argument("--ds", default="")                 # snapshot date; default = today in New York
p.add_argument("--actions_days", type=int, default=60)  # firm actions refresh window; 0 = full history
p.add_argument("--max_fail_pct", type=float, default=20.0)
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession, functions as F  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from signalforge.common.ds import resolve_ds  # noqa: E402
from signalforge.common.spark_io import RunContext  # noqa: E402
from signalforge.sources.yfinance.fetch import fetch_all  # noqa: E402

spark = SparkSession.builder.getOrCreate()
run = RunContext(spark=spark, catalog=args.catalog, source="yfinance", ds=resolve_ds(args.ds))

needed = ["ref.watchlist", "ops.ingest_log", "bronze.yf_daily_prices",
          "bronze.yf_price_targets", "bronze.yf_recommendations", "bronze.yf_upgrades_downgrades"]
missing = [t for t in needed if not spark.catalog.tableExists(f"{run.catalog}.{t}")]
if missing:
    raise RuntimeError(f"missing tables {missing} in {run.catalog}; run the one-time setup job first")

wl = spark.table(f"{run.catalog}.ref.watchlist")
latest = wl.agg(F.max("ds")).first()[0]
tickers = [r.ticker for r in wl.where((F.col("ds") == latest) & F.col("is_active")).collect()]
if not tickers:
    raise RuntimeError(f"No active tickers in {run.catalog}.ref.watchlist (latest ds={latest}); "
                       "run the watchlist_snapshot task first")
print(f"fetching {len(tickers)} tickers (watchlist ds={latest}), period={args.period}, ds={run.ds}, batch={run.batch_id}")

if args.actions_days < 0:
    raise ValueError("--actions_days must be >= 0 (0 = full history)")
actions_since = (None if args.actions_days == 0
                 else (date.fromisoformat(run.ds) - timedelta(days=args.actions_days)).isoformat())
print(f"firm actions since {actions_since or 'the start of history'}")
res = fetch_all(tickers, period=args.period, ds=run.ds, actions_since=actions_since)
run.write_ingest_log("yfinance_daily", res.log)

# Check the failure rate BEFORE writing: a partition replace would drop failed tickers'
# rows from those ds partitions, so a bad run must leave the tables untouched.
failed = [r["ticker"] for r in res.log if r["status"] == "fail"]
fail_pct = 100.0 * len(failed) / max(len(tickers), 1)
print(f"fetched: {len(tickers) - len(failed)} ok, {len(failed)} failed {failed}")
if fail_pct > args.max_fail_pct:
    raise RuntimeError(f"{fail_pct:.0f}% of tickers failed (limit {args.max_fail_pct}%), "
                       f"nothing written: {failed}")

prices, targets, recs, actions = res.frames()
# Tickers whose fetch failed keep their existing rows in the replaced partitions.
run.replace_partitions(prices, "bronze.yf_daily_prices", ["ds", "ticker"], keep=res.failed["prices"])
run.replace_partitions(targets, "bronze.yf_price_targets", ["ds", "ticker"], keep=res.failed["targets"])
run.replace_partitions(recs, "bronze.yf_recommendations", ["ds", "ticker", "period"], keep=res.failed["recs"])
run.replace_partitions(actions, "bronze.yf_upgrades_downgrades", ["ds", "ticker", "firm", "grade_ts"],
                       keep=res.failed["actions"])
print("done")
