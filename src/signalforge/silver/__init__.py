"""Silver layer: clean, typed, quality-checked tables with derived fields.

tables.py  DDL (structure only)
specs.py   one spec per silver table: bronze source, row key, lookback, transform SQL
Built by common/build_job.py --layer silver (engine: common/build.py, rules: common/quality.py).
"""
