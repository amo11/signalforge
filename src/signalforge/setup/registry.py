"""Every table SignalForge owns, in creation order. Used by the setup job and by the tests."""
from __future__ import annotations

from signalforge import sources
from signalforge.setup import shared_tables
from signalforge.gold import tables as gold_tables
from signalforge.silver import tables as silver_tables


def all_ddl(c: str, wanted_sources: list[str] | None = None) -> list[str]:
    names = wanted_sources or sources.available()
    return (shared_tables.ddl(c)
            + [s for n in names for s in sources.tables_module(n).ddl(c)]
            + silver_tables.ddl(c)
            + gold_tables.ddl(c))
