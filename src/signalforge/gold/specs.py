"""Gold: one table per question, keyed by trading date (firm actions: by action date), built from silver only.

Analyst data is joined AS OF each trading day: the latest snapshot on or before that day (within
30 days), never a later one, so no row ever sees the future. Flags fire only on the day a new
snapshot arrived. Divisions use try_divide (serverless runs ANSI SQL).
"""
from __future__ import annotations

from signalforge.common.spec import Spec

_WINDOW_DAYS = 30


def _asof(left: str, right: str) -> str:
    """Join condition: right snapshot on or before the left trading day, within the window."""
    return (f"{right}.ticker = {left}.ticker AND {right}.ds <= {left}.ds AND "
            f"{right}.ds >= date_format(date_sub(to_date({left}.ds), {_WINDOW_DAYS}), 'yyyy-MM-dd')")


def _ticker_daily(good: str, ds_pred: str, lineage: str, c: str) -> str:
    return f"""
WITH p AS (
  SELECT ticker, ds, close, adj_close, volume, return_1d, range_pct, volume_vs_20d,
         try_divide(adj_close, lag(adj_close, 5) OVER w) - 1 AS return_5d,
         try_divide(adj_close, lag(adj_close, 20) OVER w) - 1 AS return_20d,
         stddev(return_1d) OVER (PARTITION BY ticker ORDER BY ds ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS volatility_20d
  FROM {good}
  WINDOW w AS (PARTITION BY ticker ORDER BY ds)),
t AS (
  SELECT p.ticker, p.ds, a.ds AS targets_snapshot_ds, a.target_low, a.target_mean, a.target_high,
         a.target_spread_pct, a.target_mean_chg_pct
  FROM p JOIN {c}.silver.analyst_targets a ON {_asof('p', 'a')}
  QUALIFY row_number() OVER (PARTITION BY p.ticker, p.ds ORDER BY a.ds DESC) = 1),
r AS (
  SELECT ticker, ds, consensus_score, bullish_pct, total_analysts,
         consensus_score - lag(consensus_score) OVER (PARTITION BY ticker ORDER BY ds) AS consensus_score_chg
  FROM {c}.silver.analyst_consensus WHERE period = '0m'),
rc AS (
  SELECT p.ticker, p.ds, r.ds AS consensus_snapshot_ds, r.consensus_score, r.bullish_pct,
         r.total_analysts, r.consensus_score_chg
  FROM p JOIN r ON {_asof('p', 'r')}
  QUALIFY row_number() OVER (PARTITION BY p.ticker, p.ds ORDER BY r.ds DESC) = 1),
x AS (
  SELECT p.ticker, p.close, p.adj_close, p.volume, p.return_1d, p.return_5d, p.return_20d,
         p.volatility_20d, p.range_pct, p.volume_vs_20d,
         t.targets_snapshot_ds, t.target_low, t.target_mean, t.target_high,
         try_divide(t.target_mean, p.close) - 1 AS upside_vs_close, t.target_spread_pct,
         rc.consensus_snapshot_ds, rc.consensus_score, rc.bullish_pct, rc.total_analysts,
         coalesce(p.volume_vs_20d >= 2, false) AS unusual_volume,
         coalesce(t.targets_snapshot_ds = p.ds AND t.target_mean_chg_pct > 0, false) AS target_raised,
         coalesce(t.targets_snapshot_ds = p.ds AND t.target_mean_chg_pct < 0, false) AS target_cut,
         coalesce(rc.consensus_snapshot_ds = p.ds AND rc.consensus_score_chg < 0, false) AS consensus_improved,
         coalesce(rc.consensus_snapshot_ds = p.ds AND rc.consensus_score_chg > 0, false) AS consensus_worsened,
         {lineage}, p.ds
  FROM p LEFT JOIN t ON t.ticker = p.ticker AND t.ds = p.ds
         LEFT JOIN rc ON rc.ticker = p.ticker AND rc.ds = p.ds)
SELECT * FROM x WHERE {ds_pred}"""


def _analyst_events(good: str, ds_pred: str, lineage: str, c: str) -> str:
    return f"""
WITH tgt AS (
  SELECT ticker, ds, prev_snapshot_ds, 'target_mean' AS metric,
         prev_target_mean AS old_value, target_mean AS new_value, target_mean_chg_pct AS change_pct,
         CASE WHEN target_mean > prev_target_mean THEN 'target_raised' ELSE 'target_cut' END AS event_type
  FROM {good}
  WHERE prev_target_mean IS NOT NULL AND target_mean <> prev_target_mean),
con AS (
  SELECT ticker, ds, prev_ds AS prev_snapshot_ds, 'consensus_score' AS metric,
         prev_score AS old_value, consensus_score AS new_value,
         try_divide(consensus_score, prev_score) - 1 AS change_pct,
         CASE WHEN consensus_score < prev_score THEN 'consensus_improved' ELSE 'consensus_worsened' END AS event_type
  FROM (SELECT ticker, ds, consensus_score,
               lag(consensus_score) OVER w AS prev_score, lag(ds) OVER w AS prev_ds
        FROM {c}.silver.analyst_consensus WHERE period = '0m'
        WINDOW w AS (PARTITION BY ticker ORDER BY ds))
  WHERE prev_score IS NOT NULL AND consensus_score <> prev_score),
e AS (SELECT * FROM tgt UNION ALL SELECT * FROM con)
SELECT ticker, event_type, metric, old_value, new_value, change_pct, prev_snapshot_ds,
       concat(ticker, ': ', replace(event_type, '_', ' '), ', ', replace(metric, '_', ' '), ' ',
              format_number(old_value, 2), ' -> ', format_number(new_value, 2),
              ' (', format_number(change_pct * 100, 1), '%) since ', prev_snapshot_ds) AS description,
       {lineage}, ds
FROM e WHERE {ds_pred}"""


def _market_daily(good: str, ds_pred: str, lineage: str, c: str) -> str:
    return f"""
SELECT count(*) AS tickers,
       count_if(return_1d > 0) AS advancers,
       count_if(return_1d < 0) AS decliners,
       count_if(return_1d = 0 OR return_1d IS NULL) AS unchanged,
       avg(return_1d) AS avg_return_1d,
       median(return_1d) AS median_return_1d,
       max_by(ticker, return_1d) AS top_gainer, max(return_1d) AS top_gainer_return,
       min_by(ticker, return_1d) AS top_loser, min(return_1d) AS top_loser_return,
       count_if(unusual_volume) AS unusual_volume_count,
       avg(upside_vs_close) AS avg_upside_vs_close,
       count_if(target_raised) AS targets_raised,
       count_if(target_cut) AS targets_cut,
       {lineage}, ds
FROM {good} WHERE {ds_pred}
GROUP BY ds"""


_BUCKETS = {1: "strong_buy", 2: "buy", 3: "hold", 4: "sell", 5: "strong_sell"}
_VERBS = {"upgrade": "upgrades", "downgrade": "downgrades", "initiate": "initiates coverage of",
          "maintain": "maintains", "reiterate": "reiterates"}


def _firm_actions(good: str, ds_pred: str, lineage: str, c: str) -> str:
    bucket = " ".join(f"WHEN {k} THEN '{v}'" for k, v in _BUCKETS.items())
    verb = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in _VERBS.items())
    return f"""
WITH a AS (
  SELECT *,
         CASE WHEN target_action = 'adjusts' THEN 'split_adjusted'
              WHEN target_action = 'removes' OR (price_target IS NULL AND prior_price_target IS NOT NULL) THEN 'removed'
              WHEN price_target IS NULL THEN 'none'
              WHEN prior_price_target IS NULL THEN 'new'
              WHEN price_target > prior_price_target THEN 'raised'
              WHEN price_target < prior_price_target THEN 'cut'
              ELSE 'unchanged' END AS target_direction
  FROM {good} WHERE {ds_pred})
SELECT ticker, action_ts, firm, action, from_rating, to_rating, to_rating_score,
       CASE to_rating_score {bucket} END AS rating_bucket,
       to_rating_score - from_rating_score AS rating_score_chg,
       price_target, prior_price_target, target_direction,
       CASE WHEN target_direction IN ('raised', 'cut', 'unchanged') THEN target_chg_pct END AS target_chg_pct,
       concat(firm, ' ', CASE action {verb} ELSE coalesce(action, 'rates') END, ' ', ticker,
              CASE WHEN to_rating IS NULL THEN ''
                   WHEN action IN ('upgrade', 'downgrade') THEN concat(' to ', to_rating)
                   ELSE concat(' at ', to_rating) END,
              CASE WHEN action IN ('upgrade', 'downgrade') AND from_rating IS NOT NULL
                   THEN concat(' (from ', from_rating, ')') ELSE '' END,
              CASE target_direction
                WHEN 'raised' THEN concat('; target raised ', format_number(prior_price_target, 2), ' -> ',
                                          format_number(price_target, 2), ' (+', format_number(target_chg_pct * 100, 1), '%)')
                WHEN 'cut' THEN concat('; target cut ', format_number(prior_price_target, 2), ' -> ',
                                       format_number(price_target, 2), ' (', format_number(target_chg_pct * 100, 1), '%)')
                WHEN 'unchanged' THEN concat('; target kept at ', format_number(price_target, 2))
                WHEN 'new' THEN concat('; target set at ', format_number(price_target, 2))
                WHEN 'removed' THEN '; target removed'
                WHEN 'split_adjusted' THEN coalesce(concat('; target adjusted for a stock split to ',
                                                           format_number(price_target, 2)), '; target adjusted for a stock split')
                ELSE '' END) AS description,
       {lineage}, ds
FROM a"""


SPECS = [
    Spec("gold.ticker_daily", "silver.daily_prices", "ticker", 45, _ticker_daily, source_ts="_built_ts",
         extra_sources=(("silver.analyst_targets", "_built_ts"), ("silver.analyst_consensus", "_built_ts"))),
    Spec("gold.analyst_events", "silver.analyst_targets", "ticker", 0, _analyst_events, source_ts="_built_ts",
         extra_sources=(("silver.analyst_consensus", "_built_ts"),)),
    Spec("gold.firm_actions", "silver.firm_actions", "concat(firm, '|', CAST(action_ts AS STRING))", 0,
         _firm_actions, source_ts="_built_ts"),
    # Built from gold.ticker_daily, so it must come after it.
    Spec("gold.market_daily", "gold.ticker_daily", "ds", 0, _market_daily, source_ts="_built_ts"),
]
