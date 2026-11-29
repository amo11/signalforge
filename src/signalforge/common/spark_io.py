"""Shared Spark helpers used by every source: metadata stamping, ds-partition replace, and the ingest log."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid

import pandas as pd
from pyspark.sql import DataFrame, SparkSession, functions as F

from signalforge.common.partitions import assert_unique, ds_values, keep_predicate, replace_predicate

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

    def replace_partitions(self, pdf: pd.DataFrame, table: str, keys: list[str],
                           keep: list[str] | None = None) -> int:
        """Rewrite every ds partition present in pdf with exactly pdf's rows.

        Atomic per table (one Delta commit via REPLACE WHERE). Partitions not in pdf are left
        alone, so a backfill of any date range is just a re-run. `keys` is the table's grain,
        checked for duplicates first because a replace doesn't dedupe. An empty frame writes
        nothing (it never wipes partitions).

        `keep`: tickers whose fetch failed this run. Their existing rows in the partitions being
        replaced are carried into the same commit (with their original lineage columns), so
        one failed API call never deletes good history. Tickers that were simply not requested
        (e.g. removed from the watchlist) are not kept.
        """
        if pdf.empty:
            print(f"{table}: nothing to write")
            return 0
        assert_unique(pdf, keys)
        ds_list = ds_values(pdf)
        target = f"{self.catalog}.{table}"
        schema = self.spark.table(target).schema
        cols = [f.name for f in schema]
        batch = self.stamp(self.spark.createDataFrame(pdf)).select(
            *[F.col(f.name).cast(f.dataType) for f in schema])  # match the table by name and type

        keep = sorted(set(keep or []) - set(pdf["ticker"]))   # never duplicate a fresh row
        carried = 0
        if keep:
            # Read the last good rows into memory first (a few tickers x a few days), so the
            # write below doesn't read the table it is replacing.
            old = self.spark.table(target).where(keep_predicate(ds_list, keep)).toPandas()
            carried = len(old)
            if carried:
                batch = batch.unionByName(self.spark.createDataFrame(old, schema=schema))

        view = f"src_{uuid.uuid4().hex[:8]}"
        batch.createOrReplaceTempView(view)
        col_list = ", ".join(f"`{c}`" for c in cols)
        self.spark.sql(f"INSERT INTO {target} REPLACE WHERE {replace_predicate(ds_list)} "
                       f"SELECT {col_list} FROM {view}")
        print(f"{table}: replaced {len(ds_list)} ds partition(s) with {len(pdf)} new rows "
              f"({ds_list[0]} .. {ds_list[-1]})"
              + (f"; carried forward {carried} existing row(s) for failed {keep}" if keep else ""))
        return len(pdf) + carried

    def write_ingest_log(self, job: str, rows: list[dict]) -> None:
        """Append one row per entity (e.g. ticker) to ops.ingest_log."""
        # Explicit schema: if every entity succeeded, `error` is all None and can't be inferred.
        log = self.spark.createDataFrame(rows, schema=INGEST_LOG_SCHEMA).select(
            F.lit(self.started_at).cast("timestamp").alias("run_ts"), F.lit(job).alias("job"),
            F.lit(self.batch_id).alias("batch_id"), "ticker", "status", "price_rows",
            "target_rows", "rec_rows", "error", F.lit(self.ds).alias("ds"))
        log.write.mode("append").saveAsTable(f"{self.catalog}.ops.ingest_log")
