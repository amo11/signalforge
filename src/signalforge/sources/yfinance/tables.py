"""Bronze tables owned by the yfinance source. All partitioned daily on ds.

Structure only. Descriptions, tags and keys live in contracts/bronze/*.yml and are applied
by the setup job, so there is one source of truth for metadata.
"""


def ddl(c: str) -> list[str]:
    meta = "_ingest_ts TIMESTAMP, _batch_id STRING, _source STRING"
    return [
f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_daily_prices (
  ticker STRING NOT NULL,
  open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, adj_close DOUBLE,
  volume BIGINT,
  {meta},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_price_targets (
  ticker STRING NOT NULL,
  current_price DOUBLE, target_low DOUBLE, target_high DOUBLE,
  target_mean DOUBLE, target_median DOUBLE,
  payload STRING,
  {meta},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_recommendations (
  ticker STRING NOT NULL,
  period STRING,
  strong_buy BIGINT, buy BIGINT, hold BIGINT, sell BIGINT, strong_sell BIGINT,
  {meta},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_upgrades_downgrades (
  ticker STRING NOT NULL,
  grade_ts TIMESTAMP NOT NULL,
  firm STRING NOT NULL,
  to_grade STRING, from_grade STRING, action STRING, price_target_action STRING,
  current_price_target DOUBLE, prior_price_target DOUBLE,
  {meta},
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",
    ]
