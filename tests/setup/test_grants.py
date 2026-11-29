import pytest

from signalforge.setup.grants import parse_principals, read_grants


def test_parse_principals_splits_and_trims():
    assert parse_principals("") == []
    assert parse_principals("account users, data-readers ,") == ["account users", "data-readers"]


def test_parse_principals_rejects_backticks():
    with pytest.raises(ValueError):
        parse_principals("x` ; DROP CATALOG y; --")


def test_read_grants_are_read_only_and_catalog_wide():
    stmts = read_grants("signalforge_prod", ["account users"])
    assert stmts == ["GRANT USE CATALOG, USE SCHEMA, SELECT ON CATALOG signalforge_prod TO `account users`"]
    assert not any(w in stmts[0] for w in ("MODIFY", "ALL PRIVILEGES", "MANAGE", "CREATE"))
