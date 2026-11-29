"""Metadata is part of the definition of done: every table has a complete, accurate contract."""
from pathlib import Path

import pytest

from signalforge import sources
from signalforge.metadata import contracts as mc
from signalforge.metadata.dictionary import CONTRACTS, OUT, render
from signalforge.setup import shared_tables

DDL = shared_tables.ddl("cat") + [s for n in sources.available() for s in sources.tables_module(n).ddl("cat")]
ALL = {c.table: c for c in mc.load_all(CONTRACTS)}


def test_every_table_has_a_contract_and_no_orphans():
    tables = {mc.ddl_table(s) for s in DDL}
    assert tables == set(ALL), f"missing: {tables - set(ALL)}, orphan contracts: {set(ALL) - tables}"


@pytest.mark.parametrize("stmt", DDL, ids=lambda s: mc.ddl_table(s))
def test_contract_is_complete_and_matches_ddl(stmt):
    c = ALL[mc.ddl_table(stmt)]
    assert mc.problems(c, mc.ddl_columns(stmt)) == []


def test_example_sql_uses_only_described_tables():
    for c in ALL.values():
        for q in c.example_questions:
            assert q["question"].strip() and q["sql"].strip()
            assert c.table in q["sql"], f"{c.table}: example should query its own table"


def test_comments_and_statements():
    c = ALL["bronze.yf_recommendations"]
    assert "Grain:" in c.table_comment() and "ds =" in c.table_comment()
    assert "Unit: analysts" in c.column_comment("buy")
    stmts = mc.comment_statements(c, "cat.bronze.yf_recommendations", None, {})
    assert len(stmts) == 1 + len(c.columns)
    # nothing changes -> nothing to run (each COMMENT is a Delta commit)
    same = {col: c.column_comment(col) for col in c.columns}
    assert mc.comment_statements(c, "x", c.table_comment(), same) == []
    assert mc.pk_statements(c, "x", ["ds", "ticker", "period"]) == []
    assert mc.pk_statements(c, "x", [])[-1].endswith("PRIMARY KEY (`ds`, `ticker`, `period`)")


def test_sql_string_escaping():
    assert mc.sql_str("it's") == "'it\\'s'"


def test_contract_problems_are_caught():
    c = ALL["ops.ingest_log"]
    assert any("not in contract" in p for p in mc.problems(c, list(c.columns) + ["new_col"]))
    broken = mc.Contract(**{**c.__dict__, "columns": {**c.columns, "x": {"description": " "}}})
    assert any("no description" in p for p in mc.problems(broken))


def test_ddl_columns_is_quote_aware():
    stmt = "CREATE TABLE IF NOT EXISTS c.s.t (a STRING COMMENT 'x, y', b INT, ds STRING NOT NULL) PARTITIONED BY (ds)"
    assert mc.ddl_columns(stmt) == ["a", "b", "ds"]


def test_data_dictionary_is_up_to_date():
    current = Path(OUT).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert current == render(list(ALL.values())), \
        "docs/DATA_DICTIONARY.md is stale: run `uv run python src/signalforge/metadata/dictionary.py`"
