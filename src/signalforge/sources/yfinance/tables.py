"""Bronze tables owned by the yfinance source. All partitioned daily on ds."""


def ddl(c: str) -> list[str]:
    meta = "_ingest_ts TIMESTAMP COMMENT 'When this row was written', " \
           "_batch_id STRING COMMENT 'Job run id that wrote this row', " \
           "_source STRING COMMENT 'yfinance'"
    return [
f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_daily_prices (
  ticker STRING NOT NULL COMMENT 'Ticker symbol',
  open DOUBLE, high DOUBLE, low DOUBLE,
  close DOUBLE COMMENT 'Unadjusted close',
  adj_close DOUBLE COMMENT 'Close adjusted for splits and dividends',
  volume BIGINT COMMENT 'Shares traded',
  {meta},
  ds STRING NOT NULL COMMENT 'Trading date (exchange-local), daily partition, YYYY-MM-DD'
) PARTITIONED BY (ds)
COMMENT 'Daily OHLCV bars from yfinance. One row per ticker per trading day (ds). Each run rewrites the ds partitions it loads (recent days get refreshed because Yahoo revises them).'""",

f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_price_targets (
  ticker STRING NOT NULL,
  current_price DOUBLE COMMENT 'Price Yahoo reported alongside the targets',
  target_low DOUBLE COMMENT 'Lowest analyst price target',
  target_high DOUBLE COMMENT 'Highest analyst price target',
  target_mean DOUBLE COMMENT 'Mean analyst price target',
  target_median DOUBLE COMMENT 'Median analyst price target',
  payload STRING COMMENT 'Raw JSON exactly as returned by yfinance',
  {meta},
  ds STRING NOT NULL COMMENT 'Snapshot date, daily partition, YYYY-MM-DD'
) PARTITIONED BY (ds)
COMMENT 'Daily snapshot of Wall Street analyst price targets. One row per ticker per ds.'""",

f"""CREATE TABLE IF NOT EXISTS {c}.bronze.yf_recommendations (
  ticker STRING NOT NULL,
  period STRING COMMENT '0m = current month, -1m = last month, ...',
  strong_buy BIGINT, buy BIGINT, hold BIGINT, sell BIGINT, strong_sell BIGINT,
  {meta},
  ds STRING NOT NULL COMMENT 'Snapshot date, daily partition, YYYY-MM-DD'
) PARTITIONED BY (ds)
COMMENT 'Daily snapshot of analyst buy/hold/sell counts. One row per ticker, period and ds.'""",
    ]
