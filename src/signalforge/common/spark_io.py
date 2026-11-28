"""Shared Spark helpers used by every source: metadata stamping, ds-partition replace, and the ingest log."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid

import pandas as pd
from pyspark.sql import DataFrame, SparkSession, functions as F

from signalforge.common.partitions import assert_unique, replace_predicate, ds_values

INGEST_LOG_SCHEMA = ("ticker STRING, status STRING, price_rows INT, target_rows INT, "
                     "rec_rows INT, error STRING")


@dataclass
class RunContext:
    """Identifies one ingest run; its values are stamped onto every row it writes."""
    spark: SparkSession
    catalog: str
    source: str
    ds: str
    batch_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def stamp(self, sdf: DataFrame) -> DataFrame:
        return (sdf.withColumn("_ingest_ts", F.lit(self.started_at).cast("timestamp"))
                   .withColumn("_batch_id", F.lit(self.batch_id))
                   .withColumn("_source", F.lit(self.source)))

    def replace_partitions(self, pdf: pd.DataFrame, table: str, keys: list[str]) -> int:
        """Rewrite every ds partition present in pdf with exactly pdf's rows.

        Atomic per table (one Delta commit via REPLACE WHERE). Partitions not in pdf are left
        alone, so a backfill of any date range is just a re-run. `keys` is the table's grain,
        checked for duplicates first because a replace doesn't dedupe. An empty frame writes
        nothing (it never wipes partitions).
        """
        if pdf.empty:
            print(f"{table}: nothing to write")
            return 0
        assert_unique(pdf, keys)
        ds_list = ds_values(pdf)
        target = f"{self.catalog}.{table}"
        view = f"src_{uuid.uuid4().hex[:8]}"
        self.stamp(self.spark.createDataFrame(pdf)).createOrReplaceTempView(view)
        cols = ", ".join(f"`{c}`" for c in self.spark.table(target).columns)  # match by name
        self.spark.sql(f"INSERT INTO {target} REPLACE WHERE {replace_predicate(ds_list)} "
                       f"SELECT {cols} FROM {view}")
        print(f"{table}: replaced {len(ds_list)} ds partition(s) with {len(pdf)} rows "
              f"({ds_list[0]} .. {ds_list[-1]})")
        return len(pdf)

    def write_ingest_log(self, job: str, rows: list[dict]) -> None:
        """Append one row per entity (e.g. ticker) to ops.ingest_log."""
        # Explicit schema: if every entity succeeded, `error` is all None and can't be inferred.
        log = self.spark.createDataFrame(rows, schema=INGEST_LOG_SCHEMA).select(
            F.lit(self.started_at).cast("timestamp").alias("run_ts"), F.lit(job).alias("job"),
            F.lit(self.batch_id).alias("batch_id"), "ticker", "status", "price_rows",
            "target_rows", "rec_rows", "error", F.lit(self.ds).alias("ds"))
        log.write.mode("append").saveAsTable(f"{self.catalog}.ops.ingest_log")
