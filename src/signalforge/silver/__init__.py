"""Silver layer: clean, typed, quality-checked tables with derived fields.

tables.py  DDL (structure only)
specs.py   one spec per silver table: bronze source, row key, lookback, transform SQL
quality.py pure SQL builders for the data quality rules declared in the contracts
job.py     daily task: find stale partitions, quarantine bad rows, rebuild, log results
"""
