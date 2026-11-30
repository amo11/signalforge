"""Gold tables (structure only; descriptions and quality rules live in contracts/gold/)."""


def ddl(c: str) -> list[str]:
    lineage = "_built_ts TIMESTAMP, _batch_id STRING"
    return [
f"""CREATE TABLE IF NOT EXISTS {c}.gold.ticker_daily (
  ticker STRING NOT NULL,
  close DOUBLE, adj_close DOUBLE, volume BIGINT,
  return_1d DOUBLE, return_5d DOUBLE, return_20d DOUBLE, volatility_20d DOUBLE,
  range_pct DOUBLE, volume_vs_20d DOUBLE,
  targets_snapshot_ds STRING, target_low DOUBLE, target_mean DOUBLE, target_high DOUBLE,
  upside_vs_close DOUBLE, target_spread_pct DOUBLE,
  consensus_snapshot_ds STRING, consensus_score DOUBLE, bullish_pct DOUBLE, total_analysts BIGINT,
  unusual_volume BOOLEAN, target_raised BOOLEAN, target_cut BOOLEAN,
  consensus_improved BOOLEAN, consensus_worsened BOOLEAN,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.gold.analyst_events (
  ticker STRING NOT NULL,
  event_type STRING NOT NULL,
  metric STRING, old_value DOUBLE, new_value DOUBLE, change_pct DOUBLE,
  prev_snapshot_ds STRING, description STRING,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.gold.firm_actions (
  ticker STRING NOT NULL,
  action_ts TIMESTAMP NOT NULL,
  firm STRING NOT NULL,
  action STRING, from_rating STRING, to_rating STRING, to_rating_score INT, rating_bucket STRING,
  rating_score_chg INT,
  price_target DOUBLE, prior_price_target DOUBLE, target_direction STRING, target_chg_pct DOUBLE,
  description STRING,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.gold.market_daily (
  tickers BIGINT, advancers BIGINT, decliners BIGINT, unchanged BIGINT,
  avg_return_1d DOUBLE, median_return_1d DOUBLE,
  top_gainer STRING, top_gainer_return DOUBLE, top_loser STRING, top_loser_return DOUBLE,
  unusual_volume_count BIGINT, avg_upside_vs_close DOUBLE, targets_raised BIGINT, targets_cut BIGINT,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",
    ]
