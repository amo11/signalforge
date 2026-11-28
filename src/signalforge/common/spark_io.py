"""Shared Spark helpers used by every source: metadata stamping, MERGE by ds, and the ingest log."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid

import pandas as pd
from pyspark.sql import DataFrame, SparkSession, functions as F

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

    def merge(self, pdf: pd.DataFrame, table: str, keys: list[str]) -> int:
        """Upsert a pandas frame into `catalog.table` on keys (which must include ds).

        The target is restricted to the ds partitions present in pdf, so the MERGE prunes
        instead of scanning the whole table. Re-running a day never duplicates rows.
        """
        if "ds" not in keys:
            raise ValueError("MERGE keys must include ds")
        if pdf.empty:
            print(f"{table}: nothing to write")
            return 0
        view = f"src_{uuid.uuid4().hex[:8]}"
        self.stamp(self.spark.createDataFrame(pdf)).createOrReplaceTempView(view)
        ds_list = ", ".join(f"'{d}'" for d in sorted(pdf["ds"].unique()))
        on = f"t.ds IN ({ds_list}) AND " + " AND ".join(f"t.{k} = s.{k}" for k in keys)
        self.spark.sql(f"MERGE INTO {self.catalog}.{table} t USING {view} s ON {on} "
                       "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        print(f"{table}: merged {len(pdf)} rows into {pdf['ds'].nunique()} ds partition(s)")
        return len(pdf)

    def write_ingest_log(self, job: str, rows: list[dict]) -> None:
        """Append one row per entity (e.g. ticker) to ops.ingest_log."""
        # Explicit schema: if every entity succeeded, `error` is all None and can't be inferred.
        log = self.spark.createDataFrame(rows, schema=INGEST_LOG_SCHEMA).select(
            F.lit(self.started_at).cast("timestamp").alias("run_ts"), F.lit(job).alias("job"),
            F.lit(self.batch_id).alias("batch_id"), "ticker", "status", "price_rows",
            "target_rows", "rec_rows", "error", F.lit(self.ds).alias("ds"))
        log.write.mode("append").saveAsTable(f"{self.catalog}.ops.ingest_log")
