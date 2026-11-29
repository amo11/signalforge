"""SQL builders for the data quality rules declared in contracts (pure, unit-tested).

A rule is {name, check, action}: `check` is a SQL boolean that is TRUE for a good row. NULL
counts as a failure.
  quarantine  runs on the source rows; failing rows are set aside with the reason.
  warn        runs on the output rows; failures are counted, rows are kept.
  fail        runs on the output rows; any failure means the table is not written.
"""
from __future__ import annotations

import re

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_ID = re.compile(r"^[A-Za-z0-9_.\-]+$")


def _safe(value: str, pattern=_ID) -> str:
    if not pattern.match(value):
        raise ValueError(f"unsafe identifier/literal: {value!r}")
    return value


def passes(check: str) -> str:
    """A rule as a boolean that treats NULL as a failure."""
    return f"coalesce(({check}), false)"


def rules_for(quality: list[dict], action: str) -> list[dict]:
    return [q for q in quality if q["action"] == action]


def good_filter(quality: list[dict]) -> str:
    """WHERE clause keeping only rows that pass every quarantine rule."""
    rules = rules_for(quality, "quarantine")
    return " AND ".join(passes(r["check"]) for r in rules) or "true"


def quarantine_select(table: str, quality: list[dict], row_key: str, src_view: str,
                      ds_pred: str, batch_id: str) -> str:
    """One row per (failing source row, rule), shaped like quarantine.silver_rejects."""
    rules = rules_for(quality, "quarantine")
    _safe(table); _safe(src_view); _safe(batch_id)
    parts = [
        f"SELECT '{table}' AS table_name, '{_safe(r['name'], _NAME)}' AS rule, {row_key} AS row_key, "
        f"ticker, to_json(struct(*)) AS source_row, current_timestamp() AS _built_ts, "
        f"'{batch_id}' AS _batch_id, ds FROM {src_view} WHERE ({ds_pred}) AND NOT {passes(r['check'])}"
        for r in rules
    ]
    if not parts:  # no rules: an empty result that still clears old rejects for these partitions
        parts = [f"SELECT '{table}' AS table_name, 'none' AS rule, {row_key} AS row_key, ticker, "
                 f"to_json(struct(*)) AS source_row, current_timestamp() AS _built_ts, "
                 f"'{batch_id}' AS _batch_id, ds FROM {src_view} WHERE false"]
    return "\nUNION ALL\n".join(parts)


def counts_select(quality: list[dict], action: str, view: str, ds_pred: str) -> str:
    """One pass computing checked rows and failures per rule: columns `checked`, then one per rule."""
    rules = rules_for(quality, action)
    fails = "".join(f", count_if(NOT {passes(r['check'])}) AS `{_safe(r['name'], _NAME)}`" for r in rules)
    return f"SELECT count(*) AS checked{fails} FROM {_safe(view)} WHERE {ds_pred}"


def stale_from_sql(catalog: str, source: str, table: str, source_ts: str = "_ingest_ts") -> str:
    """Earliest source ds whose data is newer than what the target (or its quarantine) last built.

    The target rebuilds every partition from there on, because later rows depend on earlier
    ones (previous close, 20-day windows, previous snapshot). NULL = up to date.
    """
    for x in (catalog, source, table, source_ts):
        _safe(x)
    return f"""
WITH b AS (SELECT ds, max({source_ts}) AS ts FROM {catalog}.{source} GROUP BY ds),
     s AS (SELECT ds, max(_built_ts) AS ts FROM (
             SELECT ds, _built_ts FROM {catalog}.{table}
             UNION ALL
             SELECT ds, _built_ts FROM {catalog}.quarantine.silver_rejects WHERE table_name = '{table}')
           GROUP BY ds)
SELECT min(b.ds) AS ds FROM b LEFT JOIN s USING (ds) WHERE s.ts IS NULL OR b.ts > s.ts"""


def too_many_rejects(checked: int, failed_by_rule: dict[str, int], max_pct: float) -> list[str]:
    """Quarantine rules whose failure rate is over the limit (likely an upstream break)."""
    if checked == 0:
        return []
    return [f"{r}: {n}/{checked}" for r, n in failed_by_rule.items() if 100.0 * n / checked > max_pct]


def changed_since_sql(catalog: str, source: str, table: str, source_ts: str = "_built_ts") -> str:
    """Earliest ds of a secondary source with rows newer than the target's last build.

    Used for inputs whose ds means something else (e.g. analyst snapshots feeding trading-day
    rows): anything newer than the last build means "rebuild from that ds on".
    """
    for x in (catalog, source, table, source_ts):
        _safe(x)
    return (f"SELECT min(ds) AS ds FROM {catalog}.{source} WHERE {source_ts} > "
            f"(SELECT coalesce(max(_built_ts), TIMESTAMP '1970-01-01') FROM {catalog}.{table})")
