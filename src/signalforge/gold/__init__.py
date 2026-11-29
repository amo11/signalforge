"""Gold layer: one table per question, keyed by trading date, ready for dashboards and agents.

tables.py  DDL (structure only)
specs.py   ticker_daily (as-of joined analyst data), analyst_events, market_daily
Built by common/build_job.py --layer gold, after silver.
"""
