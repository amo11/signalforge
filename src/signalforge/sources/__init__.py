"""One sub-package per data source. Each source provides:

    fetch.py   pure-Python fetch + normalize (no Spark, unit-tested)
    tables.py  ddl(catalog) -> list[str] of CREATE TABLE IF NOT EXISTS statements (partitioned by ds)
    job.py     Lakeflow Job entry point

To add a source: create sources/<name>/ with those three files, plus resources/<name>.job.yml,
then re-run the one-time setup job (it creates every source's tables).
"""
import importlib
import pkgutil


def available() -> list[str]:
    """Names of all source packages under signalforge.sources."""
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg)


def tables_module(name: str):
    if name not in available():
        raise ValueError(f"Unknown source {name!r}; available: {available()}")
    return importlib.import_module(f"{__name__}.{name}.tables")
