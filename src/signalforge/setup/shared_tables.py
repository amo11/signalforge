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

f"""CREATE TABLE IF NOT EXISTS {c}.quarantine.silver_rejects (
  table_name STRING NOT NULL, rule STRING NOT NULL, row_key STRING NOT NULL,
  ticker STRING, source_row STRING,
  _built_ts TIMESTAMP, _batch_id STRING,
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.ops.dq_results (
  run_ts TIMESTAMP, batch_id STRING NOT NULL, table_name STRING NOT NULL, rule STRING NOT NULL,
  action STRING, ds_from STRING, ds_to STRING,
  checked_rows BIGINT, failed_rows BIGINT, passed BOOLEAN,
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",

f"""CREATE TABLE IF NOT EXISTS {c}.ops.genie_eval_results (
  run_ts TIMESTAMP, eval_run_id STRING NOT NULL, space_id STRING, question_id STRING NOT NULL,
  question STRING, assessment STRING, reasons STRING, expected_sql STRING, genie_sql STRING,
  ds STRING NOT NULL
) PARTITIONED BY (ds)""",
    ]
