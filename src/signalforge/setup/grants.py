"""Read-only access grants applied by the setup job (pure, so it can be unit-tested)."""
from __future__ import annotations

READ_PRIVILEGES = "USE CATALOG, USE SCHEMA, SELECT"


def parse_principals(raw: str) -> list[str]:
    """Comma-separated principal names -> list. Rejects backticks so names can't break quoting."""
    names = [p.strip() for p in raw.split(",") if p.strip()]
    for n in names:
        if "`" in n:
            raise ValueError(f"principal name may not contain a backtick: {n!r}")
    return names


def read_grants(catalog: str, principals: list[str]) -> list[str]:
    """GRANT statements giving each principal read-only access to the whole catalog.

    Granted at catalog level, so they cover every current and future schema and table.
    Writes stay with the catalog owner (the deploy identity).
    """
    return [f"GRANT {READ_PRIVILEGES} ON CATALOG {catalog} TO `{p}`" for p in principals]
