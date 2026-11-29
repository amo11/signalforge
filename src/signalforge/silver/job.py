"""Daily task: rebuild silver from bronze, with quality rules from the contracts.

For each silver table:
  1. Find the earliest bronze ds that changed since silver last built it (or everything with
     --full_refresh). Rebuild that ds and every later one (later rows depend on earlier ones).
  2. Load the source rows for those partitions plus a lookback window.
  3. Quarantine rules (from contracts/silver/<table>.yml): failing rows go to
     quarantine.silver_rejects with the rule name; the rest are "good".
  4. Transform the good rows, evaluate warn rules on the output.
  5. Log every rule's checked/failed counts to ops.dq_results. If a quarantine rule rejects more
     than --max_reject_pct of rows, stop BEFORE writing (likely an upstream break).
  6. Replace the silver partitions and the matching quarantine partitions in one commit each.
"""
import argparse
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)
p.add_argument("--contracts_path", required=True)
p.add_argument("--ds", default="")                    # run date for ops.dq_results; default today (NY)
p.add_argument("--full_refresh", default="false")     # "true" = rebuild every partition
p.add_argument("--max_reject_pct", type=float, default=20.0)
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge.common.ds import resolve_ds  # noqa: E402
from signalforge.metadata.contracts import load_all  # noqa: E402
from signalforge.silver import quality as dq  # noqa: E402
from signalforge.silver.specs import SPECS  # noqa: E402

spark = SparkSession.builder.getOrCreate()
c = args.catalog
run_ds = resolve_ds(args.ds)
batch_id = str(uuid.uuid4())
run_ts = datetime.now(timezone.utc)
full = args.full_refresh.strip().lower() == "true"
contracts = {k.table: k for k in load_all(Path(args.contracts_path))}

for t in [s.table for s in SPECS] + [s.source for s in SPECS] + ["quarantine.silver_rejects", "ops.dq_results"]:
    if not spark.catalog.tableExists(f"{c}.{t}"):
        raise RuntimeError(f"missing table {c}.{t}; run the one-time setup job first")

dq_rows, failures = [], []
for spec in SPECS:
    quality = contracts[spec.table].quality
    if full:
        start = spark.sql(f"SELECT min(ds) AS ds FROM {c}.{spec.source}").first().ds
    else:
        start = spark.sql(dq.stale_from_sql(c, spec.source, spec.table)).first().ds
    if start is None:
        print(f"{spec.table}: up to date")
        continue
    resolve_ds(start)  # validated before it reaches SQL
    end = spark.sql(f"SELECT max(ds) AS ds FROM {c}.{spec.source}").first().ds
    ds_pred = f"ds >= '{start}'"
    tag = spec.table.replace(".", "_")

    # 2. source rows for the rebuilt partitions + lookback
    spark.sql(f"""SELECT * FROM {c}.{spec.source}
                  WHERE ds >= date_format(date_sub(to_date('{start}'), {int(spec.lookback_days)}), 'yyyy-MM-dd')"""
              ).createOrReplaceTempView(f"src_{tag}")
    # 3. quarantine + good rows
    spark.sql(dq.quarantine_select(spec.table, quality, spec.row_key, f"src_{tag}", ds_pred, batch_id)
              ).createOrReplaceTempView(f"rej_{tag}")
    spark.sql(f"SELECT * FROM src_{tag} WHERE {dq.good_filter(quality)}").createOrReplaceTempView(f"good_{tag}")
    # 4. transform
    lineage = f"current_timestamp() AS _built_ts, '{batch_id}' AS _batch_id"
    spark.sql(spec.transform(f"good_{tag}", ds_pred, lineage)).createOrReplaceTempView(f"out_{tag}")

    # 5. rule results
    q_counts = spark.sql(dq.counts_select(quality, "quarantine", f"src_{tag}", ds_pred)).first().asDict()
    w_counts = spark.sql(dq.counts_select(quality, "warn", f"out_{tag}", ds_pred)).first().asDict()
    for action, counts in (("quarantine", q_counts), ("warn", w_counts)):
        checked = counts.pop("checked")
        for rule, failed in counts.items():
            dq_rows.append((run_ts, batch_id, spec.table, rule, action, start, end, checked, failed,
                            failed == 0, run_ds))
        if action == "quarantine":
            over = dq.too_many_rejects(checked, counts, args.max_reject_pct)
            if over:
                failures.append(f"{spec.table}: {over}")
    print(f"{spec.table}: ds {start}..{end}, quarantine fails {q_counts}, warn fails {w_counts}")
    if any(f.startswith(spec.table) for f in failures):
        continue  # don't write this table

    # 6. write (one atomic commit per table)
    cols = ", ".join(f"`{x}`" for x in spark.table(f"{c}.{spec.table}").columns)
    spark.sql(f"INSERT INTO {c}.{spec.table} REPLACE WHERE {ds_pred} SELECT {cols} FROM out_{tag}")
    qcols = ", ".join(f"`{x}`" for x in spark.table(f"{c}.quarantine.silver_rejects").columns)
    spark.sql(f"INSERT INTO {c}.quarantine.silver_rejects REPLACE WHERE table_name = '{spec.table}' "
              f"AND {ds_pred} SELECT {qcols} FROM rej_{tag}")
    n = spark.sql(f"SELECT count(*) AS n FROM {c}.{spec.table} WHERE {ds_pred}").first().n
    r = spark.sql(f"SELECT count(*) AS n FROM rej_{tag}").first().n
    print(f"{spec.table}: wrote {n} rows, quarantined {r} (rule hits) for ds >= {start}")

if dq_rows:
    schema = ("run_ts TIMESTAMP, batch_id STRING, table_name STRING, rule STRING, action STRING, "
              "ds_from STRING, ds_to STRING, checked_rows BIGINT, failed_rows BIGINT, passed BOOLEAN, ds STRING")
    spark.createDataFrame(dq_rows, schema=schema).write.mode("append").saveAsTable(f"{c}.ops.dq_results")
if failures:
    raise RuntimeError(f"quality gate: too many rejected rows (limit {args.max_reject_pct}%), "
                       f"those tables were not written: {failures}")
print("silver done")
