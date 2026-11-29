"""One-time setup: create every Unity Catalog object SignalForge needs, and describe it.

Run once per environment (and again after adding a source or a table). It is idempotent
(everything is CREATE ... IF NOT EXISTS), so re-running it is harmless. Daily jobs never
create objects; they fail fast and point here if something is missing.

Steps:
  1. Catalog, schemas (with descriptions), landing volume.
  2. Shared ref/ops/quarantine tables, the tables owned by each source in --sources
     (default: all), and the silver tables (setup/registry.py lists them all).
  3. Metadata from contracts/<schema>/<table>.yml: table and column comments, tags, unit
     tags, informational primary keys. Fails if a table and its contract disagree.
  4. Metric views from metric_views/<name>.yml (CREATE OR REPLACE ... WITH METRICS), tagged, then
     one query evaluates every measure so a broken definition fails here, not for a user.
  5. Read-only access on the catalog for --readers.

Convention: every table is partitioned daily on ds (STRING 'YYYY-MM-DD').
"""
import argparse
import sys
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--catalog", required=True)
p.add_argument("--src_path", required=True)        # folder containing the signalforge package
p.add_argument("--contracts_path", required=True)  # folder containing <schema>/<table>.yml
p.add_argument("--metric_views_path", default="")  # folder containing <name>.yml metric views; empty = skip
p.add_argument("--sources", default="")            # comma-separated, e.g. "yfinance"; empty = all
p.add_argument("--readers", default="")            # comma-separated principals to get read-only access
args = p.parse_args()
sys.path.insert(0, args.src_path)

from pyspark.sql import SparkSession  # noqa: E402
from signalforge import sources  # noqa: E402
from signalforge.metadata import contracts as mc  # noqa: E402
from signalforge.metadata import metric_views as mvm  # noqa: E402
from signalforge.setup.registry import all_ddl  # noqa: E402
from signalforge.setup.grants import READ_PRIVILEGES, parse_principals, read_grants  # noqa: E402

spark = SparkSession.builder.getOrCreate()
c = args.catalog
wanted = [s.strip() for s in args.sources.split(",") if s.strip()] or sources.available()

SCHEMAS = {
    "ref": "Reference data shared by every source, e.g. the ticker watchlist.",
    "bronze": "Raw data as fetched from each source, one table per source endpoint, partitioned by ds.",
    "silver": "Cleaned, typed, quality-checked tables with derived fields, one per business concept.",
    "gold": "Business-level aggregates and signals, ready for dashboards and the Genie agent.",
    "quarantine": "Rows that failed a data quality rule, with the reason, kept for inspection.",
    "ops": "Operational metadata: run logs and data quality results.",
    "metrics": "Unity Catalog metric views over gold: dimensions and measures defined once for dashboards, Genie and SQL.",
}

# 1. Catalog, schemas, volume
spark.sql(f"CREATE CATALOG IF NOT EXISTS {c}")
spark.sql(f"COMMENT ON CATALOG {c} IS {mc.sql_str('SignalForge: market and social signals lakehouse (medallion: ref, bronze, silver, gold, metrics, quarantine, ops). Every table is partitioned daily on ds.')}")
for s, desc in SCHEMAS.items():
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {c}.{s}")
    spark.sql(f"COMMENT ON SCHEMA {c}.{s} IS {mc.sql_str(desc)}")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {c}.bronze.landing COMMENT 'Raw files from the live producer'")

# 2. Tables
ddl = all_ddl(c, wanted)
for stmt in ddl:
    spark.sql(stmt)
created = [mc.ddl_table(s) for s in ddl]
print(f"tables ready: {created}")

# 3. Metadata from contracts
contracts = {k.table: k for k in mc.load_all(Path(args.contracts_path))}
missing = [t for t in created if t not in contracts]
if missing:
    raise RuntimeError(f"tables without a contract in {args.contracts_path}: {missing}")

info = f"{c}.information_schema"
for t in created:
    k = contracts[t]
    fq = f"{c}.{t}"
    cols = spark.sql(f"SELECT column_name, comment FROM {info}.columns WHERE table_schema = '{k.schema}' "
                     f"AND table_name = '{k.name}' ORDER BY ordinal_position").collect()
    bad = mc.problems(k, [r.column_name for r in cols])
    if bad:
        raise RuntimeError(f"contract for {t} does not match the table: {bad}")
    table_comment = spark.sql(f"SELECT comment FROM {info}.tables WHERE table_schema = '{k.schema}' "
                              f"AND table_name = '{k.name}'").first().comment
    pk = [r.column_name for r in spark.sql(
        f"SELECT u.column_name FROM {info}.table_constraints tc JOIN {info}.key_column_usage u "
        f"ON tc.constraint_name = u.constraint_name AND tc.table_schema = u.table_schema "
        f"WHERE tc.table_schema = '{k.schema}' AND tc.table_name = '{k.name}' "
        f"AND tc.constraint_type = 'PRIMARY KEY' ORDER BY u.ordinal_position").collect()]
    stmts = (mc.comment_statements(k, fq, table_comment, {r.column_name: r.comment for r in cols})
             + mc.tag_statements(k, fq) + mc.pk_statements(k, fq, pk))
    for stmt in stmts:
        spark.sql(stmt)
    print(f"metadata applied: {t} ({len(stmts)} statements, pk={k.primary_key})")

# 4. Metric views
if args.metric_views_path:
    for mv in mvm.load_all(Path(args.metric_views_path)):
        bad = mvm.problems(mv, contracts)
        if bad:
            raise RuntimeError(f"metric view {mv.view} is invalid: {bad}")
        spark.sql(mv.create_statement(c))
        spark.sql(mv.tag_statement(c))
        spark.sql(mv.smoke_query(c)).collect()
        print(f"metric view ready: {mv.view} ({len(mv.dimensions)} dimensions, {len(mv.measures)} measures)")

# 5. Read access
readers = parse_principals(args.readers)
for stmt in read_grants(c, readers):
    spark.sql(stmt)
if readers:
    print(f"read-only access ({READ_PRIVILEGES}) granted on {c} to {readers}")

print(f"setup complete for catalog {c}; sources={wanted}")
