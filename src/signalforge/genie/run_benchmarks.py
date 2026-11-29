"""Run the Genie space's benchmark questions, log every answer, fail below --min_accuracy.

Task of the genie_benchmarks job. Genie answers each benchmark question from genie/space.yml,
Databricks grades the answer against the reference SQL, and every result is appended to
ops.genie_eval_results, so the agent's accuracy is tracked over time like data quality is.
"""
import argparse
import sys
import time
from datetime import datetime, timezone

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)
p.add_argument("--space_id", required=True)
p.add_argument("--min_accuracy", type=float, default=0.8)
p.add_argument("--timeout_min", type=int, default=30)
args = p.parse_args()
sys.path.insert(0, args.src_path)

from databricks.sdk import WorkspaceClient  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from signalforge.common.ds import today_ds  # noqa: E402
from signalforge.genie import benchmarks as gb  # noqa: E402

spark = SparkSession.builder.getOrCreate()
api = WorkspaceClient().api_client
sid = args.space_id
run_ts = datetime.now(timezone.utc).replace(tzinfo=None)

run = api.do("POST", gb.EVAL_RUNS.format(space_id=sid), body={})
rid = run["eval_run_id"]
print(f"eval run {rid} started on space {sid}: {run.get('num_questions')} questions")

deadline = time.time() + args.timeout_min * 60
while run.get("eval_run_status") == "RUNNING":
    if time.time() > deadline:
        raise TimeoutError(f"eval run {rid} still running after {args.timeout_min} min")
    time.sleep(15)
    run = api.do("GET", gb.EVAL_RUN.format(space_id=sid, run_id=rid))
if run.get("eval_run_status") != "DONE":
    raise RuntimeError(f"eval run {rid} ended as {run.get('eval_run_status')}")

results, token = [], None
while True:
    page = api.do("GET", gb.EVAL_RESULTS.format(space_id=sid, run_id=rid),
                  query={"page_token": token} if token else None)
    results += page.get("eval_results", [])
    token = page.get("next_page_token")
    if not token:
        break

rows = []
for r in results:
    detail = api.do("GET", gb.EVAL_RESULT.format(space_id=sid, run_id=rid, result_id=r["result_id"]))
    rows.append(gb.result_row({**detail, "_eval_run_id": rid}, r.get("question", ""), run_ts, today_ds()))

table = f"{args.catalog}.ops.genie_eval_results"
if rows:   # append-only ops log; the table's own schema, so all-NULL columns (e.g. reasons) still type
    schema = spark.table(table).schema
    spark.createDataFrame([tuple(r[c] for c in schema.names) for r in rows], schema) \
        .write.mode("append").saveAsTable(table)

s = gb.score(rows)
print(gb.report(rows))
print(f"\nGenie benchmarks: {s} (minimum {args.min_accuracy:.0%})")
if not s.passes(args.min_accuracy):
    raise RuntimeError(f"Genie accuracy {s.accuracy:.0%} is below {args.min_accuracy:.0%}: see ops.genie_eval_results")
