import pytest

from app.evaluation.graders import DETERMINISTIC, contains_all, exact_match, json_schema, numeric, sql_result
from app.seed.tasks import TASKS


@pytest.mark.parametrize("task", [t for t in TASKS if t["eval_method"] in DETERMINISTIC], ids=lambda t: t["task_key"])
def test_reference_answers_pass_their_graders(task):
    r = DETERMINISTIC[task["eval_method"]](task["reference_answer"], task["eval_config"])
    assert r.passed, r.details


def test_benchmark_shape():
    assert len(TASKS) == 30
    assert sum(t["eval_method"] != "judge" for t in TASKS) >= 20
    cats = {}
    for t in TASKS:
        cats[t["category"]] = cats.get(t["category"], 0) + 1
    assert len(cats) == 12 and min(cats.values()) >= 2
    assert len({t["task_key"] for t in TASKS}) == 30


def test_numeric_uses_text_after_final_answer():
    assert numeric("I first thought 7.\nFINAL ANSWER: 3", {"value": 3, "tolerance": 0}).passed
    assert not numeric("FINAL ANSWER: 4", {"value": 3, "tolerance": 0.5}).passed
    r = numeric("FINAL ANSWER: not sure", {"value": 3})
    assert r.failure_type == "invalid_output_format"


def test_numeric_handles_currency_and_commas():
    assert numeric("FINAL ANSWER: $1,890.00", {"value": 1890, "tolerance": 0.01}).passed


def test_exact_match_normalizes_case_and_punctuation():
    assert exact_match("FINAL ANSWER: **ana.**", {"answer": "Ana"}).passed
    assert not exact_match("FINAL ANSWER: Dee", {"answer": "Ana"}).passed


def test_json_schema_reports_invalid_json():
    r = json_schema("FINAL ANSWER: {not json", {"schema": {"type": "object"}})
    assert not r.passed and r.failure_type == "invalid_output_format"


def test_json_schema_partial_credit():
    cfg = {"schema": {"type": "object"}, "expected": {"a": 1, "b": "x"}}
    r = json_schema('```json\n{"a": 1, "b": "y"}\n```', cfg)
    assert r.score == 0.5 and not r.passed


def test_contains_all_accepts_alternatives():
    cfg = {"terms": [["30 June", "June 30"], ["14"]]}
    assert contains_all("FINAL ANSWER: closes June 30; 14 staff", cfg).passed


SETUP = "CREATE TABLE t (x INTEGER); INSERT INTO t VALUES (1),(2);"


def test_sql_rejects_anything_but_one_select():
    for q in ["DROP TABLE t", "SELECT 1; DROP TABLE t", "DELETE FROM t", "UPDATE t SET x = 0"]:
        r = sql_result(f"```sql\n{q}\n```", {"setup": SETUP, "expected": [[1]]})
        assert not r.passed and r.failure_type == "invalid_output_format", q


def test_sql_compares_rows():
    cfg = {"setup": SETUP, "expected": [[3]], "ordered": True}
    assert sql_result("```sql\nSELECT SUM(x) FROM t\n```", cfg).passed
    assert not sql_result("```sql\nSELECT COUNT(*) FROM t\n```", cfg).passed
