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
