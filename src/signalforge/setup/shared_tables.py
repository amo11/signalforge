"""DDL for the tables shared by every source (ref + ops). Descriptions live in contracts/."""


def ddl(c: str) -> list[str]:
    return [
f"""CREATE TABLE IF NOT EXISTS {c}.ref.watchlist (
  ticker STRING NOT NULL,
  company_name STRING,
  asset_type STRING,
  requires_cashtag BOOLEAN,
  is_active BOOLEAN,
  _loaded_at TIMESTAMP,
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.ops.ingest_log (
  run_ts TIMESTAMP, job STRING, batch_id STRING, ticker STRING,
  status STRING,
  price_rows INT, target_rows INT, rec_rows INT,
  error STRING,
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",
    ]
