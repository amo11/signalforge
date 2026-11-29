"""Metadata as code: one YAML contract per table (contracts/<schema>/<table>.yml).

The setup job applies contracts to Unity Catalog (table/column comments, tags, primary
keys); CI checks they cover every column and match the DDL; dictionary.py renders
docs/DATA_DICTIONARY.md from them. Written so humans AND agents (Genie, LLMs) can
understand and query the data correctly.
"""
