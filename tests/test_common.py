import pytest

from signalforge import sources
from signalforge.common.ds import resolve_ds, today_ds


def test_resolve_ds_defaults_to_today_and_validates():
    assert resolve_ds("") == today_ds()
    assert resolve_ds("2026-11-20") == "2026-11-20"
    with pytest.raises(ValueError):
        resolve_ds("2026-11-20'; DROP TABLE x; --")


def test_sources_are_discovered_and_expose_ddl():
    assert "yfinance" in sources.available()
    stmts = sources.tables_module("yfinance").ddl("cat")
    assert stmts and all("PARTITIONED BY (ds)" in s for s in stmts)


def test_unknown_source_rejected():
    with pytest.raises(ValueError):
        sources.tables_module("nope")


# --- ds-partition writes -------------------------------------------------------------
import pandas as pd  # noqa: E402

from signalforge.common.partitions import assert_unique, ds_values, replace_predicate  # noqa: E402


def test_ds_values_sorted_distinct_and_validated():
    pdf = pd.DataFrame({"ds": ["2026-11-20", "2026-11-18", "2026-11-20"], "ticker": ["A", "A", "B"]})
    assert ds_values(pdf) == ["2026-11-18", "2026-11-20"]
    assert replace_predicate(ds_values(pdf)) == "ds IN ('2026-11-18', '2026-11-20')"
    for bad in (["2026-11-20'; DROP TABLE x; --"], ["2026/11/20"], [None], [""]):
        with pytest.raises(ValueError):
            ds_values(pd.DataFrame({"ds": bad}))


def test_replace_predicate_refuses_empty():
    with pytest.raises(ValueError):
        replace_predicate([])


def test_assert_unique_catches_duplicate_grain():
    ok = pd.DataFrame({"ds": ["2026-11-20", "2026-11-20"], "ticker": ["A", "B"]})
    assert_unique(ok, ["ds", "ticker"])
    with pytest.raises(ValueError):
        assert_unique(pd.concat([ok, ok.head(1)]), ["ds", "ticker"])
    with pytest.raises(ValueError):
        assert_unique(ok, ["ticker"])  # grain must include ds


from signalforge.common.partitions import keep_predicate  # noqa: E402


def test_keep_predicate_scopes_to_partitions_and_failed_tickers():
    assert keep_predicate(["2026-11-24", "2026-11-25"], ["TSLA", "BRK.B", "TSLA"]) == (
        "ds IN ('2026-11-24', '2026-11-25') AND ticker IN ('BRK.B', 'TSLA')")
    with pytest.raises(ValueError):
        keep_predicate(["2026-11-24"], [])
    with pytest.raises(ValueError):
        keep_predicate(["2026-11-24"], ["TSLA'); DROP TABLE x; --"])
