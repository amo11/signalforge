"""One spec per silver table: where it comes from and how it is built.

`transform(good_view, ds_pred, lineage)` returns a SELECT over the quality-checked source rows
(which include `lookback_days` of history before the rebuilt partitions) producing exactly the
silver table's columns. Divisions use try_divide (serverless runs with ANSI SQL on).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Spec:
    table: str                       # silver.<name>
    source: str                      # bronze.<name>
    row_key: str                     # SQL expr identifying a source row inside its ds
    lookback_days: int               # history needed before the first rebuilt ds
    transform: Callable[[str, str, str], str]


def _daily_prices(good: str, ds_pred: str, lineage: str) -> str:
    return f"""
WITH w AS (
  SELECT *,
         lag(adj_close) OVER (PARTITION BY ticker ORDER BY ds) AS prev_adj_close,
         lag(close) OVER (PARTITION BY ticker ORDER BY ds) AS prev_close,
         avg(volume) OVER (PARTITION BY ticker ORDER BY ds ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS avg_volume_20d
  FROM {good})
SELECT ticker, open, high, low, close, adj_close, volume, prev_adj_close,
       try_divide(adj_close, prev_adj_close) - 1 AS return_1d,
       try_divide(open, prev_close) - 1 AS gap_pct,
       try_divide(high - low, close) AS range_pct,
       avg_volume_20d,
       try_divide(volume, avg_volume_20d) AS volume_vs_20d,
       {lineage}, ds
FROM w WHERE {ds_pred}"""


def _analyst_targets(good: str, ds_pred: str, lineage: str) -> str:
    return f"""
WITH w AS (
  SELECT *,
         lag(ds) OVER (PARTITION BY ticker ORDER BY ds) AS prev_ds,
         lag(target_low) OVER (PARTITION BY ticker ORDER BY ds) AS prev_low,
         lag(target_mean) OVER (PARTITION BY ticker ORDER BY ds) AS prev_mean,
         lag(target_median) OVER (PARTITION BY ticker ORDER BY ds) AS prev_median,
         lag(target_high) OVER (PARTITION BY ticker ORDER BY ds) AS prev_high
  FROM {good})
SELECT ticker, current_price, target_low, target_mean, target_median, target_high,
       try_divide(target_mean, current_price) - 1 AS upside_pct,
       try_divide(target_high - target_low, target_mean) AS target_spread_pct,
       prev_ds AS prev_snapshot_ds,
       prev_mean AS prev_target_mean,
       try_divide(target_mean, prev_mean) - 1 AS target_mean_chg_pct,
       CASE WHEN prev_ds IS NULL THEN NULL
            ELSE NOT (target_low <=> prev_low AND target_mean <=> prev_mean
                      AND target_median <=> prev_median AND target_high <=> prev_high) END AS is_changed,
       {lineage}, ds
FROM w WHERE {ds_pred}"""


def _analyst_consensus(good: str, ds_pred: str, lineage: str) -> str:
    total = "(strong_buy + buy + hold + sell + strong_sell)"
    return f"""
SELECT ticker, period,
       add_months(trunc(to_date(ds), 'MM'), try_cast(replace(period, 'm', '') AS INT)) AS rec_month,
       strong_buy, buy, hold, sell, strong_sell,
       {total} AS total_analysts,
       try_divide(strong_buy + buy, {total}) AS bullish_pct,
       try_divide(sell + strong_sell, {total}) AS bearish_pct,
       try_divide(1 * strong_buy + 2 * buy + 3 * hold + 4 * sell + 5 * strong_sell, {total}) AS consensus_score,
       {lineage}, ds
FROM {good} WHERE {ds_pred}"""


SPECS = [
    Spec("silver.daily_prices", "bronze.yf_daily_prices", "ticker", 45, _daily_prices),
    Spec("silver.analyst_targets", "bronze.yf_price_targets", "ticker", 30, _analyst_targets),
    Spec("silver.analyst_consensus", "bronze.yf_recommendations", "concat(ticker, '|', period)", 0,
         _analyst_consensus),
]
