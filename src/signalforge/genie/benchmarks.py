"""Genie benchmark runs: pure logic (no Spark, no network) so it can be unit-tested.

A benchmark is a question from genie/space.yml with a reference SQL. Databricks grades each of
Genie's answers by comparing its result with the reference result: assessment GOOD, BAD or
NEEDS_REVIEW. Only GOOD counts as correct.
"""
from __future__ import annotations

from dataclasses import dataclass

EVAL_RUNS = "/api/2.0/genie/spaces/{space_id}/eval-runs"
EVAL_RUN = EVAL_RUNS + "/{run_id}"
EVAL_RESULTS = EVAL_RUN + "/results"
EVAL_RESULT = EVAL_RESULTS + "/{result_id}"
RESULT_COLUMNS = ("run_ts", "eval_run_id", "space_id", "question_id", "question", "assessment",
                  "reasons", "expected_sql", "genie_sql", "ds")


@dataclass(frozen=True)
class Score:
    correct: int
    needs_review: int
    total: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0

    def passes(self, min_accuracy: float) -> bool:
        return self.total > 0 and self.accuracy >= min_accuracy

    def __str__(self) -> str:
        return (f"{self.correct}/{self.total} correct ({self.accuracy:.0%}), "
                f"{self.needs_review} need review")


def _sql(responses: list[dict] | None) -> str | None:
    parts = [r.get("response", "") for r in responses or [] if r.get("response_type", "SQL") == "SQL"]
    return "\n".join(parts) or None


def result_row(detail: dict, question: str, run_ts, ds: str) -> dict:
    """One ops.genie_eval_results row from a result-details payload."""
    reasons = detail.get("assessment_reasons") or []
    return {
        "run_ts": run_ts, "eval_run_id": detail.get("eval_run_id") or detail.get("_eval_run_id"),
        "space_id": detail.get("space_id"), "question_id": detail.get("benchmark_question_id"),
        "question": question, "assessment": detail.get("assessment") or "UNKNOWN",
        "reasons": ", ".join(reasons) or None,
        "expected_sql": _sql(detail.get("expected_response")),
        "genie_sql": _sql(detail.get("actual_response")), "ds": ds,
    }


def score(rows: list[dict]) -> Score:
    return Score(correct=sum(r["assessment"] == "GOOD" for r in rows),
                 needs_review=sum(r["assessment"] == "NEEDS_REVIEW" for r in rows),
                 total=len(rows))


def report(rows: list[dict]) -> str:
    """Human-readable lines for the job log, misses first."""
    lines = []
    for r in sorted(rows, key=lambda r: (r["assessment"] == "GOOD", r["question"])):
        mark = "ok  " if r["assessment"] == "GOOD" else "MISS"
        lines.append(f"{mark} {r['question']}" + (f"  [{r['reasons']}]" if r["reasons"] else ""))
    return "\n".join(lines)
