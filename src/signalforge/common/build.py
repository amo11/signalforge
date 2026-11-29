"""Shared engine for derived layers (silver, gold): change detection, quality rules, writes.

For each Spec, in order:
  1. Start = earliest primary-source ds newer than what the target last built (per partition),
     or the earliest ds of a secondary source changed since the last build. Rebuild that ds and
     every later one, because later rows depend on earlier ones. --full_refresh: everything.
  2. Source rows for those partitions plus the spec's lookback.
  3. quarantine rules (from the table's contract) on the source rows: failures go to
     quarantine.silver_rejects with the rule name; the rest are "good".
  4. transform(good) -> output; warn and fail rules on the output.
  5. Every rule's counts -> ops.dq_results. A quarantine rule rejecting > max_reject_pct of rows,
     or any fail-rule failure, means the table is NOT written and the run fails at the end.
  6. Replace the target partitions (and their quarantine rows), one atomic commit each.
"""
from __future__ import annotations

from datetime import datetime

from pyspark.sql import SparkSession

from signalforge.common import quality as dq
from signalforge.common.ds import resolve_ds
from signalforge.common.spec import Spec

DQ_SCHEMA = ("run_ts TIMESTAMP, batch_id STRING, table_name STRING, rule STRING, action STRING, "
             "ds_from STRING, ds_to STRING, checked_rows BIGINT, failed_rows BIGINT, passed BOOLEAN, ds STRING")


def _start(spark: SparkSession, c: str, spec: Spec, full: bool) -> str | None:
    if full:
        return spark.sql(f"SELECT min(ds) AS ds FROM {c}.{spec.source}").first().ds
    starts = [spark.sql(dq.stale_from_sql(c, spec.source, spec.table, spec.source_ts)).first().ds]
    for src, ts in spec.extra_sources:
        starts.append(spark.sql(dq.changed_since_sql(c, src, spec.table, ts)).first().ds)
    starts = [s for s in starts if s]
    return min(starts) if starts else None


def build_all(spark: SparkSession, c: str, specs: list[Spec], contracts: dict, batch_id: str,
              run_ts: datetime, run_ds: str, full: bool, max_reject_pct: float) -> None:
    needed = {t for s in specs for t in [s.table, s.source, *[x for x, _ in s.extra_sources]]}
    needed |= {"quarantine.silver_rejects", "ops.dq_results"}
    missing = [t for t in sorted(needed) if not spark.catalog.tableExists(f"{c}.{t}")]
    if missing:
        raise RuntimeError(f"missing tables {missing} in {c}; run the one-time setup job first")

    dq_rows, failures = [], []
    for spec in specs:
        quality = contracts[spec.table].quality
        start = _start(spark, c, spec, full)
        if start is None:
            print(f"{spec.table}: up to date")
            continue
        resolve_ds(start)  # validated before it reaches SQL
        end = spark.sql(f"SELECT max(ds) AS ds FROM {c}.{spec.source}").first().ds
        ds_pred = f"ds >= '{start}'"
        tag = spec.table.replace(".", "_")

        spark.sql(f"""SELECT * FROM {c}.{spec.source}
                      WHERE ds >= date_format(date_sub(to_date('{start}'), {int(spec.lookback_days)}), 'yyyy-MM-dd')"""
                  ).createOrReplaceTempView(f"src_{tag}")
        spark.sql(dq.quarantine_select(spec.table, quality, spec.row_key, f"src_{tag}", ds_pred, batch_id)
                  ).createOrReplaceTempView(f"rej_{tag}")
        spark.sql(f"SELECT * FROM src_{tag} WHERE {dq.good_filter(quality)}").createOrReplaceTempView(f"good_{tag}")
        lineage = f"current_timestamp() AS _built_ts, '{batch_id}' AS _batch_id"
        spark.sql(spec.transform(f"good_{tag}", ds_pred, lineage, c)).createOrReplaceTempView(f"out_{tag}")

        blocked = []
        summary = {}
        for action, view in (("quarantine", f"src_{tag}"), ("warn", f"out_{tag}"), ("fail", f"out_{tag}")):
            if not dq.rules_for(quality, action):
                continue
            counts = spark.sql(dq.counts_select(quality, action, view, ds_pred)).first().asDict()
            checked = counts.pop("checked")
            summary[action] = counts
            for rule, failed in counts.items():
                dq_rows.append((run_ts, batch_id, spec.table, rule, action, start, end, checked, failed,
                                failed == 0, run_ds))
            if action == "quarantine":
                blocked += dq.too_many_rejects(checked, counts, max_reject_pct)
            if action == "fail":
                blocked += [f"{r}: {n} row(s)" for r, n in counts.items() if n]
        print(f"{spec.table}: ds {start}..{end}, rule failures {summary}")
        if blocked:
            failures.append(f"{spec.table}: {blocked}")
            continue  # don't write this table

        cols = ", ".join(f"`{x}`" for x in spark.table(f"{c}.{spec.table}").columns)
        spark.sql(f"INSERT INTO {c}.{spec.table} REPLACE WHERE {ds_pred} SELECT {cols} FROM out_{tag}")
        qcols = ", ".join(f"`{x}`" for x in spark.table(f"{c}.quarantine.silver_rejects").columns)
        spark.sql(f"INSERT INTO {c}.quarantine.silver_rejects REPLACE WHERE table_name = '{spec.table}' "
                  f"AND {ds_pred} SELECT {qcols} FROM rej_{tag}")
        n = spark.sql(f"SELECT count(*) AS n FROM {c}.{spec.table} WHERE {ds_pred}").first().n
        r = spark.sql(f"SELECT count(*) AS n FROM rej_{tag}").first().n
        print(f"{spec.table}: wrote {n} rows, quarantined {r} (rule hits) for ds >= {start}")

    if dq_rows:
        spark.createDataFrame(dq_rows, schema=DQ_SCHEMA).write.mode("append").saveAsTable(f"{c}.ops.dq_results")
    if failures:
        raise RuntimeError(f"quality gate: these tables were not written: {failures}")
