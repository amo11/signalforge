"""The Genie space is generated from genie/space.yml + contracts + metric views, never edited by hand."""
from pathlib import Path

import yaml

from signalforge.genie import space as gs

SPACE, CONTRACTS, VIEWS = gs.load_inputs()
RESOURCE = yaml.safe_load(Path(gs.OUT).read_text(encoding="utf-8"))["resources"]["genie_spaces"][gs.RESOURCE_KEY]
SERIALIZED = RESOURCE["serialized_space"]


def test_space_definition_is_valid():
    assert gs.problems(SPACE, CONTRACTS, VIEWS) == []


def test_generated_resource_is_up_to_date():
    current = Path(gs.OUT).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert current == gs.render(SPACE, CONTRACTS, VIEWS), \
        "resources/genie.space.yml is stale: run `uv run python src/signalforge/genie/space.py`"


def test_every_identifier_and_sql_is_catalog_qualified():
    ids = [t["identifier"] for t in SERIALIZED["data_sources"]["tables"]]
    assert ids == sorted(ids) and all(i.startswith("${var.catalog}.") for i in ids)
    sqls = [e["sql"][0] for e in SERIALIZED["instructions"]["example_question_sqls"]]
    sqls += [b["answer"][0]["content"][0] for b in SERIALIZED["benchmarks"]["questions"]]
    known = gs.known_objects(CONTRACTS, VIEWS)
    for sql in sqls:
        unqualified = [ref for ref in gs.table_refs(sql, known)
                       if f"${{var.catalog}}.{ref}" not in sql]
        assert not unqualified, f"unqualified {unqualified} in:\n{sql}"


def test_space_reads_gold_metrics_and_ref_only():
    for t in SPACE["tables"]:
        assert t.split(".")[0] in ("gold", "metrics", "ref"), f"{t}: the agent answers from gold, not silver/bronze"


def test_examples_come_from_contracts_and_metric_views():
    expected = sum(len(VIEWS[t].example_questions if t in VIEWS else CONTRACTS[t].example_questions)
                   for t in SPACE["tables"])
    assert len(SERIALIZED["instructions"]["example_question_sqls"]) == expected


def test_instructions_include_every_cannot_answer():
    text = SERIALIZED["instructions"]["text_instructions"][0]["content"][0]
    for t in SPACE["tables"]:
        for item in (VIEWS[t].cannot_answer if t in VIEWS else []):
            assert " ".join(item.split()) in text


def test_ids_are_unique_stable_hex():
    ids = ([q["id"] for q in SERIALIZED["config"]["sample_questions"]]
           + [e["id"] for e in SERIALIZED["instructions"]["example_question_sqls"]]
           + [b["id"] for b in SERIALIZED["benchmarks"]["questions"]])
    assert len(ids) == len(set(ids)) and all(len(i) == 32 and int(i, 16) >= 0 for i in ids)
    assert gs.serialized_space(SPACE, CONTRACTS, VIEWS) == gs.serialized_space(SPACE, CONTRACTS, VIEWS)


def test_problems_catch_leaks_and_scope():
    example_q = gs.examples(SPACE, CONTRACTS, VIEWS)[0]["question"]
    leaky = {**SPACE, "benchmarks": SPACE["benchmarks"] + [{"question": example_q.upper(), "sql": "SELECT 1 FROM gold.ticker_daily"}]}
    assert any("repeats an example" in p for p in gs.problems(leaky, CONTRACTS, VIEWS))
    outside = {**SPACE, "benchmarks": SPACE["benchmarks"] + [{"question": "x?", "sql": "SELECT * FROM silver.daily_prices"}]}
    assert any("not in the space" in p for p in gs.problems(outside, CONTRACTS, VIEWS))
    few = {**SPACE, "benchmarks": SPACE["benchmarks"][:3]}
    assert any("at least" in p for p in gs.problems(few, CONTRACTS, VIEWS))
    bad_col = {**SPACE, "entity_matching": {"gold.ticker_daily": ["tickr"]}}
    assert any("tickr is not a column" in p for p in gs.problems(bad_col, CONTRACTS, VIEWS))


def test_qualify_leaves_unknown_and_qualified_names_alone():
    known = {"gold.ticker_daily"}
    assert gs.qualify("SELECT a.b FROM gold.ticker_daily a JOIN x.y", known) == \
        "SELECT a.b FROM ${var.catalog}.gold.ticker_daily a JOIN x.y"
    assert gs.qualify("FROM cat.gold.ticker_daily", known) == "FROM cat.gold.ticker_daily"
