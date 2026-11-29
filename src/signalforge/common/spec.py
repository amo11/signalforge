"""How a derived (silver/gold) table is built: pure description, no Spark."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class Spec:
    table: str                       # e.g. silver.daily_prices
    source: str                      # primary source: drives the rebuilt ds range and quarantine
    row_key: str                     # SQL expr identifying a source row inside its ds
    lookback_days: int               # history of the primary source needed before the first rebuilt ds
    # transform(good_view, ds_pred, lineage, catalog) -> SELECT producing the table's columns.
    # good_view = primary source rows that passed the quarantine rules (with the lookback).
    transform: Callable[[str, str, str, str], str]
    source_ts: str = "_ingest_ts"    # change-detection timestamp on the primary source
    # Secondary inputs read inside the transform: (table, timestamp column). Rows newer than the
    # target's last build also trigger a rebuild from their ds on.
    extra_sources: tuple = field(default_factory=tuple)
