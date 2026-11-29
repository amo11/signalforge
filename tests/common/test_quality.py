import pytest

from signalforge.metadata.contracts import load_all
from signalforge.metadata.dictionary import CONTRACTS
from signalforge.setup.registry import all_ddl
from signalforge.metadata.contracts import ddl_columns, ddl_table
from signalforge.common import quality as dq
from signalforge.gold.specs import SPECS as GOLD
from signalforge.silver.specs import SPECS as SILVER

CONTRACTS_BY_TABLE = {c.table: c for c in load_all(CONTRACTS)}
RULES = [{"name": "pos", "check": "x > 0", "action": "quarantine", "description": "d"},
         {"name": "big", "check": "y < 9", "action": "warn", "description": "d"}]


def test_null_counts_as_failure():
    assert dq.passes("x > 0") == "coalesce((x > 0), false)"


def test_good_filter_uses_only_quarantine_rules():
    assert dq.good_filter(RULES) == "coalesce((x > 0), false)"
    assert dq.good_filter([]) == "true"


def test_quarantine_select_one_branch_per_rule():
    sql = dq.quarantine_select("silver.t", RULES, "ticker", "src_v", "ds >= '2026-11-20'", "b-1")
    assert sql.count("SELECT") == 1 and "'pos' AS rule" in sql and "NOT coalesce((x > 0), false)" in sql
    assert "WHERE false" in dq.quarantine_select("silver.t", [], "ticker", "src_v", "true", "b-1")
    with pytest.raises(ValueError):
        dq.quarantine_select("silver.t'; DROP", RULES, "ticker", "src_v", "true", "b-1")


def test_counts_select():
    sql = dq.counts_select(RULES, "warn", "out_v", "true")
    assert sql == "SELECT count(*) AS checked, count_if(NOT coalesce((y < 9), false)) AS `big` FROM out_v WHERE true"


def test_reject_gate():
    assert dq.too_many_rejects(100, {"a": 20, "b": 21}, 20.0) == ["b: 21/100"]
    assert dq.too_many_rejects(0, {"a": 5}, 20.0) == []


def test_stale_detection_includes_quarantined_partitions():
    sql = dq.stale_from_sql("cat", "bronze.x", "silver.x")
    assert "quarantine.silver_rejects WHERE table_name = 'silver.x'" in sql and "b.ts > s.ts" in sql


@pytest.mark.parametrize("spec", SILVER + GOLD, ids=lambda s: s.table)
def test_every_spec_has_rules_and_outputs_its_columns(spec):
    c = CONTRACTS_BY_TABLE[spec.table]
    if spec.table.startswith("silver."):
        assert dq.rules_for(c.quality, "quarantine"), f"{spec.table} has no quarantine rules"
    assert c.quality, f"{spec.table} has no quality rules"
    sql = spec.transform("good_v", "ds >= '2026-11-20'", "current_timestamp() AS _built_ts, 'b' AS _batch_id", "cat")
    ddl = next(s for s in all_ddl("cat") if ddl_table(s) == spec.table)
    for col in ddl_columns(ddl):
        assert col in sql, f"{spec.table}: transform does not produce {col}"
    assert spec.source in CONTRACTS_BY_TABLE


def test_gold_builds_in_dependency_order_and_only_from_silver_or_gold():
    order = [s.table for s in GOLD]
    for i, spec in enumerate(GOLD):
        for src in [spec.source, *[x for x, _ in spec.extra_sources]]:
            assert src.startswith(("silver.", "gold.")), f"{spec.table} reads {src}"
            if src.startswith("gold."):
                assert src in order[:i], f"{spec.table} needs {src} built first"


def test_ticker_daily_never_looks_ahead():
    sql = GOLD[0].transform("good_v", "ds >= '2026-11-20'", "1 AS _built_ts, 'b' AS _batch_id", "cat")
    assert sql.count("a.ds <= p.ds") == 1 and sql.count("r.ds <= p.ds") == 1


def test_changed_since_sql():
    sql = dq.changed_since_sql("cat", "silver.analyst_targets", "gold.ticker_daily")
    assert "_built_ts >" in sql and "FROM cat.gold.ticker_daily" in sql
