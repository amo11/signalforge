"""Silver tables (structure only; descriptions and quality rules live in contracts/silver/)."""


def ddl(c: str) -> list[str]:
    lineage = "_built_ts TIMESTAMP, _batch_id STRING"
    return [
f"""CREATE TABLE IF NOT EXISTS {c}.silver.daily_prices (
  ticker STRING NOT NULL,
  open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, adj_close DOUBLE,
  volume BIGINT,
  prev_adj_close DOUBLE, return_1d DOUBLE, gap_pct DOUBLE, range_pct DOUBLE,
  avg_volume_20d DOUBLE, volume_vs_20d DOUBLE,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.silver.analyst_targets (
  ticker STRING NOT NULL,
  current_price DOUBLE, target_low DOUBLE, target_mean DOUBLE, target_median DOUBLE, target_high DOUBLE,
  upside_pct DOUBLE, target_spread_pct DOUBLE,
  prev_snapshot_ds STRING, prev_target_mean DOUBLE, target_mean_chg_pct DOUBLE, is_changed BOOLEAN,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.silver.analyst_consensus (
  ticker STRING NOT NULL,
  period STRING NOT NULL,
  rec_month DATE,
  strong_buy BIGINT, buy BIGINT, hold BIGINT, sell BIGINT, strong_sell BIGINT,
  total_analysts BIGINT, bullish_pct DOUBLE, bearish_pct DOUBLE, consensus_score DOUBLE,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.silver.firm_actions (
  ticker STRING NOT NULL,
  action_ts TIMESTAMP NOT NULL,
  firm STRING NOT NULL,
  action STRING, from_rating STRING, to_rating STRING, from_rating_score INT, to_rating_score INT,
  target_action STRING, price_target DOUBLE, prior_price_target DOUBLE, target_chg_pct DOUBLE,
  {lineage},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",
    ]
