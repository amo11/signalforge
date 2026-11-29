from signalforge.genie import benchmarks as gb

DETAIL = {
    "assessment": "BAD", "assessment_reasons": ["RESULT_MISSING_COLUMNS"],
    "benchmark_question_id": "q1", "space_id": "s1", "_eval_run_id": "r1",
    "expected_response": [{"response": "SELECT 1", "response_type": "SQL"}],
    "actual_response": [{"response": "SELECT 2", "response_type": "SQL"}],
}


def test_result_row_has_every_column():
    row = gb.result_row(DETAIL, "Q?", "ts", "2026-11-30")
    assert tuple(row) == gb.RESULT_COLUMNS
    assert row["eval_run_id"] == "r1" and row["reasons"] == "RESULT_MISSING_COLUMNS"
    assert (row["expected_sql"], row["genie_sql"]) == ("SELECT 1", "SELECT 2")


def test_missing_fields_dont_crash():
    row = gb.result_row({"benchmark_question_id": "q"}, "Q?", "ts", "d")
    assert row["assessment"] == "UNKNOWN" and row["reasons"] is None and row["genie_sql"] is None


def test_only_good_counts_and_threshold():
    rows = [{"assessment": a, "question": str(i), "reasons": None}
            for i, a in enumerate(["GOOD"] * 8 + ["BAD", "NEEDS_REVIEW"])]
    s = gb.score(rows)
    assert (s.correct, s.needs_review, s.total) == (8, 1, 10) and s.accuracy == 0.8
    assert s.passes(0.8) and not s.passes(0.81)
    assert not gb.score([]).passes(0.0), "no results is a failure, not 100%"
    assert gb.report(rows).splitlines()[0].startswith("MISS")
