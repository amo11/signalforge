"""Metric views are checked against the table contracts without Spark: a typo in a column or
a measure fails CI, not a dashboard."""
import re

import pytest
import yaml

from signalforge.metadata import contracts as mc
from signalforge.metadata import metric_views as mvm
from signalforge.metadata.dictionary import CONTRACTS, METRIC_VIEWS

CONTRACTS_BY_TABLE = {c.table: c for c in mc.load_all(CONTRACTS)}
VIEWS = mvm.load_all(METRIC_VIEWS)


def test_there_are_metric_views():
    assert {v.view for v in VIEWS} >= {"metrics.stock_performance", "metrics.market_breadth",
                                       "metrics.analyst_activity"}


@pytest.mark.parametrize("mv", VIEWS, ids=lambda v: v.view)
def test_metric_view_is_valid(mv):
    assert mvm.problems(mv, CONTRACTS_BY_TABLE) == []


@pytest.mark.parametrize("mv", VIEWS, ids=lambda v: v.view)
def test_metric_views_are_built_on_gold(mv):
    main, *joined = mv.source_tables()
    assert main.startswith("gold."), "metric views sit on gold, never silver or bronze"
    assert all(t.split(".")[0] in ("gold", "ref") for t in joined)


@pytest.mark.parametrize("mv", VIEWS, ids=lambda v: v.view)
def test_create_statement_substitutes_catalog_and_keeps_yaml(mv):
    stmt = mv.create_statement("cat")
    assert stmt.startswith(f"CREATE OR REPLACE VIEW cat.{mv.view}\nWITH METRICS\nLANGUAGE YAML\nAS $$\n")
    assert "${catalog}" not in stmt and "cat.gold." in stmt
    body = yaml.safe_load(stmt.split("$$")[1])
    assert body["version"] == 1.1
    # PyYAML (YAML 1.1) would turn a join's `on:` key into True; the dump must keep it a string
    for j in mv.joins:
        assert "on" in j and True not in j
    assert not mv.joins or re.search(r"\n\s+'?on'?: source\.", stmt)
    assert mv.smoke_query("cat").count("MEASURE(") == len(mv.measures)


@pytest.mark.parametrize("mv", VIEWS, ids=lambda v: v.view)
def test_unity_catalog_comment_carries_caveats_and_limits(mv):
    """Genie reads the UC comment, not the dictionary: caveats and 'can't answer' must be in it."""
    body = yaml.safe_load(mv.create_statement("cat").split("$$")[1])
    assert body["comment"] == mv.uc_comment()
    assert mv.comment in body["comment"]
    for x in mv.caveats + mv.cannot_answer:
        assert " ".join(x.split()) in body["comment"]
    assert len(body["comment"]) <= mc.MAX_TABLE_COMMENT


def test_problems_require_limits_and_enough_examples():
    mv = VIEWS[0]
    thin = mvm.MetricView(**{**mv.__dict__, "cannot_answer": [], "example_questions": mv.example_questions[:2]})
    found = mvm.problems(thin, CONTRACTS_BY_TABLE)
    assert any(p.startswith("cannot_answer is empty") for p in found)
    assert any(p.startswith(f"needs at least {mvm.MIN_EXAMPLES} example questions") for p in found)


def _broken(mv, **changes):
    return mvm.MetricView(**{**mv.__dict__, "definition": {**mv.definition, **changes}, "path": None})


def test_problems_catch_typos():
    mv = next(v for v in VIEWS if v.view == "metrics.stock_performance")
    dims, measures = mv.dimensions, mv.measures
    bad_col = _broken(mv, dimensions=dims + [{"name": "oops", "expr": "retrun_1d", "comment": "x", "display_name": "x"}])
    assert any("'retrun_1d' is not a column" in p for p in mvm.problems(bad_col, CONTRACTS_BY_TABLE))
    bad_join = _broken(mv, dimensions=dims + [{"name": "oops", "expr": "company.sector", "comment": "x", "display_name": "x"}])
    assert any("company.sector is not a column" in p for p in mvm.problems(bad_join, CONTRACTS_BY_TABLE))
    forward = _broken(mv, measures=[{"name": "a", "expr": "MEASURE(b)", "comment": "x", "display_name": "x"}] + measures)
    assert any("MEASURE(b) must refer to a measure defined above it" in p
               for p in mvm.problems(forward, CONTRACTS_BY_TABLE))
    undocumented = _broken(mv, measures=measures + [{"name": "n", "expr": "COUNT(1)"}])
    assert {"measure n: missing comment", "measure n: missing display_name"} <= set(mvm.problems(undocumented, CONTRACTS_BY_TABLE))
    no_contract = _broken(mv, source="${catalog}.gold.nope")
    assert any("gold.nope has no contract" in p for p in mvm.problems(no_contract, CONTRACTS_BY_TABLE))


def test_column_refs_ignore_strings_functions_and_keywords():
    bare, qualified = mvm.column_refs(
        "COUNT(1) FILTER (WHERE event_type = 'target_raised' AND x.y IS NOT NULL) + MEASURE(other)"
        " + CAST(DATE_TRUNC('MONTH', ds) AS DATE) + company.company_name", {"company", "source"})
    # x is not a join alias, so x.y is reported as two bare names (and then fails the column check)
    assert bare == {"event_type", "x", "y", "ds"}
    assert qualified == {("company", "company_name")}
