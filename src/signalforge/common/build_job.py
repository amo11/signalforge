"""Daily task entry point for a derived layer: --layer silver | gold.

Rebuilds the layer's changed partitions with the quality rules from the contracts. The engine
(change detection, quarantine, gates, writes) is common/build.py; each layer only lists its
specs (silver/specs.py, gold/specs.py).
"""
import argparse
import importlib
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--layer", required=True, choices=["silver", "gold"])
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)
p.add_argument("--contracts_path", required=True)
p.add_argument("--ds", default="")                    # run date for ops.dq_results; default today (NY)
p.add_argument("--full_refresh", default="false")     # "true" = rebuild every partition
p.add_argument("--max_reject_pct", type=float, default=20.0)
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge.common.build import build_all  # noqa: E402
from signalforge.common.ds import resolve_ds  # noqa: E402
from signalforge.metadata.contracts import load_all  # noqa: E402

specs = importlib.import_module(f"signalforge.{args.layer}.specs").SPECS
build_all(
    spark=SparkSession.builder.getOrCreate(), c=args.catalog, specs=specs,
    contracts={k.table: k for k in load_all(Path(args.contracts_path))},
    batch_id=str(uuid.uuid4()), run_ts=datetime.now(timezone.utc), run_ds=resolve_ds(args.ds),
    full=args.full_refresh.strip().lower() == "true", max_reject_pct=args.max_reject_pct,
)
print(f"{args.layer} done")
