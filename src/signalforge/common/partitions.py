"""Pure helpers for daily-partition writes (no Spark, so they can be unit-tested locally)."""
from __future__ import annotations

import re

import pandas as pd

from signalforge.common.ds import resolve_ds


def ds_values(pdf: pd.DataFrame) -> list[str]:
    """Sorted distinct ds values in the frame, each validated as YYYY-MM-DD."""
    if "ds" not in pdf.columns:
        raise ValueError("frame has no ds column")
    vals = sorted(str(d) for d in pdf["ds"].dropna().unique())
    if not vals or len(vals) != pdf["ds"].nunique(dropna=False):
        raise ValueError("ds must be set on every row")
    for d in vals:
        if not d or resolve_ds(d) != d:
            raise ValueError(f"bad ds value: {d!r}")
    return vals


def replace_predicate(ds_list: list[str]) -> str:
    """SQL predicate selecting exactly these ds partitions, e.g. "ds IN ('2026-11-20')"."""
    if not ds_list:
        raise ValueError("no ds partitions to replace")
    return "ds IN (" + ", ".join(f"'{d}'" for d in ds_list) + ")"


_ENTITY = re.compile(r"^[A-Za-z0-9.^=\-]{1,20}$")


def keep_predicate(ds_list: list[str], entities: list[str], column: str = "ticker") -> str:
    """SQL predicate for existing rows to carry forward: these ds partitions AND these entities.

    Used for entities (e.g. tickers) whose fetch failed this run, so the partition replace
    keeps their last good rows instead of deleting them.
    """
    if not entities:
        raise ValueError("no entities to keep")
    for e in entities:
        if not _ENTITY.match(e):
            raise ValueError(f"bad entity value: {e!r}")
    names = ", ".join(f"'{e}'" for e in sorted(set(entities)))
    return f"{replace_predicate(ds_list)} AND {column} IN ({names})"


def assert_unique(pdf: pd.DataFrame, keys: list[str]) -> None:
    """Fail if the batch has duplicate rows for the table's grain (partition replace won't dedupe)."""
    if "ds" not in keys:
        raise ValueError("keys must include ds")
    dupes = pdf[pdf.duplicated(subset=keys, keep=False)]
    if not dupes.empty:
        raise ValueError(f"{len(dupes)} rows share the same {keys}: {dupes[keys].head(5).to_dict('records')}")
