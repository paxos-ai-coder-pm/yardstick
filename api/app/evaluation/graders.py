"""Deterministic graders. Each returns a GradeResult with a score in [0, 1]."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field

import jsonschema

from ..agents.runner import extract_final_answer


@dataclass
class GradeResult:
    method: str
    score: float
    passed: bool
    details: dict = field(default_factory=dict)
    failure_type: str | None = None  # set when the output can't be graded at all


def _norm(s: str) -> str:
    s = s.strip().strip("`*_\"' .").lower()
    return re.sub(r"\s+", " ", s)


def code_blocks(text: str, lang: str | None = None) -> list[str]:
    pattern = r"```([a-zA-Z0-9_+-]*)\s*\n(.*?)```"
    blocks = []
    for m in re.finditer(pattern, text or "", re.DOTALL):
        tag = m.group(1).lower()
        if lang is None or tag == lang or (tag == "" and lang in ("python", "sql", "json")):
            blocks.append(m.group(2))
    return blocks


def exact_match(output: str, cfg: dict) -> GradeResult:
    """The final answer must be the expected one and nothing else: a second answer line (for
    example "Ana" then "Ben") is a conflicting answer and fails, even if the first line matches."""
    answer = extract_final_answer(output)
    lines = [ln for ln in (answer or "").splitlines() if ln.strip()]
    first_line = lines[0] if lines else ""
    if len(lines) > 1:
        return GradeResult("exact_match", 0.0, False, {"extracted": answer[:200], "expected": cfg["answer"],
                                                       "error": "More than one answer line"},
                           "failed_acceptance_criteria")
    ok = _norm(first_line) == _norm(cfg["answer"])
    return GradeResult("exact_match", 1.0 if ok else 0.0, ok, {"extracted": first_line[:200], "expected": cfg["answer"]},
                       None if ok else "failed_acceptance_criteria")


NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*(?:[eE]-?\d+)?|-?\.\d+")


def numeric(output: str, cfg: dict) -> GradeResult:
    answer = extract_final_answer(output)
    nums = NUM_RE.findall(answer.replace("$", "").replace("%", ""))
    if not nums:
        return GradeResult("numeric", 0.0, False, {"extracted": answer[:200]}, "invalid_output_format")
    try:
        value = float(nums[0].replace(",", ""))
    except ValueError:
        return GradeResult("numeric", 0.0, False, {"extracted": nums[0]}, "invalid_output_format")
    ok = abs(value - cfg["value"]) <= cfg.get("tolerance", 0)
    return GradeResult("numeric", 1.0 if ok else 0.0, ok, {"extracted": value, "expected": cfg["value"],
                                                           "tolerance": cfg.get("tolerance", 0)},
                       None if ok else "failed_acceptance_criteria")


def _parse_json(output: str):
    for block in reversed(code_blocks(output, "json")):
        try:
            return json.loads(block)
        except json.JSONDecodeError:
            continue
    tail = extract_final_answer(output)
    for candidate in (tail, output):
        m = re.search(r"(\{.*\}|\[.*\])", candidate or "", re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
    raise ValueError("no parseable JSON found")


def _eq(a, b) -> bool:
    # bool is a subclass of int in Python, so True would otherwise equal 1.
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    if isinstance(a, str) and isinstance(b, str):
        return _norm(a) == _norm(b)
    return a == b


def json_schema(output: str, cfg: dict) -> GradeResult:
    try:
        data = _parse_json(output)
    except ValueError as e:
        return GradeResult("json_schema", 0.0, False, {"error": str(e)}, "invalid_output_format")
    try:
        jsonschema.validate(data, cfg["schema"])
    except jsonschema.ValidationError as e:
        return GradeResult("json_schema", 0.0, False, {"error": e.message[:300]}, "invalid_output_format")
    checks: list[tuple[str, bool]] = []
    if "expected" in cfg:
        for k, v in cfg["expected"].items():
            checks.append((k, _eq(data.get(k), v)))
    if "expected_items" in cfg:
        for i, exp in enumerate(cfg["expected_items"]):
            item = data[i] if i < len(data) else {}
            checks.append((f"item{i}", all(_eq(item.get(k), v) for k, v in exp.items())))
    if not checks:
        return GradeResult("json_schema", 1.0, True, {"schema_valid": True})
    score = sum(ok for _, ok in checks) / len(checks)
    ok = score == 1.0
    return GradeResult("json_schema", score, ok, {"fields": dict(checks)}, None if ok else "failed_acceptance_criteria")


def _has_term(text: str, term: str) -> bool:
    """`term` as a whole term: "14" doesn't match inside "1400", and "410,000" doesn't match the start
    of "410,000,000". Letters or digits may not touch it, nor may a separator followed by a digit."""
    if not term:
        return False
    return re.search(r"(?<![0-9a-z])" + re.escape(term) + r"(?![0-9a-z]|[.,]\d)", text) is not None


def contains_all(output: str, cfg: dict) -> GradeResult:
    """Required concept coverage. Each entry in terms is a list of accepted spellings."""
    answer = extract_final_answer(output).lower()
    hits = {}
    for alts in cfg["terms"]:
        alts = alts if isinstance(alts, list) else [alts]
        hits[alts[0]] = any(_has_term(answer, a.lower()) for a in alts)
    if not hits:
        return GradeResult("contains_all", 0.0, False, {"error": "The task lists no required terms"},
                           "tool_execution_failure")
    score = sum(hits.values()) / len(hits)
    ok = score == 1.0
    return GradeResult("contains_all", score, ok, {"terms": hits}, None if ok else "failed_acceptance_criteria")


def sql_result(output: str, cfg: dict, timeout_ops: int = 2_000_000) -> GradeResult:
    blocks = code_blocks(output, "sql")
    query = (blocks[-1] if blocks else extract_final_answer(output)).strip().rstrip(";").strip()
    if not re.match(r"^(select|with)\b", query, re.IGNORECASE) or ";" in query:
        return GradeResult("sql_result", 0.0, False, {"query": query[:500], "error": "Not a single SELECT query"},
                           "invalid_output_format")
    setup = cfg.get("setup")
    if not isinstance(setup, str) or len(setup) > MAX_SQL_SETUP_CHARS:
        return GradeResult("sql_result", 0.0, False, {"error": "The task's SQL setup is missing or too large"},
                           "tool_execution_failure")
    con = sqlite3.connect(":memory:")
    try:
        ops = {"n": 0}

        def guard():
            ops["n"] += 1
            return 1 if ops["n"] > timeout_ops // 1000 else 0

        # Limits apply to the setup script as well as the query, and neither may touch files.
        con.set_progress_handler(guard, 1000)
        con.set_authorizer(_sql_authorizer)
        try:
            con.executescript(setup)
        except sqlite3.Error as e:
            return GradeResult("sql_result", 0.0, False, {"error": f"The task's SQL setup failed: {e}"},
                               "tool_execution_failure")
        ops["n"] = 0
        con.execute("PRAGMA query_only = ON")
        cur = con.execute(query)
        fetched = cur.fetchmany(MAX_SQL_ROWS + 1)
        if len(fetched) > MAX_SQL_ROWS:
            return GradeResult("sql_result", 0.0, False, {"query": query[:500],
                                                          "error": f"More than {MAX_SQL_ROWS} rows returned"},
                               "failed_acceptance_criteria")
        rows = [list(r) for r in fetched]
    except sqlite3.Error as e:
        return GradeResult("sql_result", 0.0, False, {"query": query[:500], "error": str(e)}, "failed_acceptance_criteria")
    finally:
        con.close()
    expected = cfg["expected"]

    def norm_row(r):
        return [round(v, 6) if isinstance(v, float) else v for v in r]

    got = [norm_row(r) for r in rows]
    exp = [norm_row(r) for r in expected]
    # Unordered: compare as multisets of typed rows (1 equals 1.0, duplicates count), like the ordered case.
    ok = got == exp if cfg.get("ordered") else Counter(map(_row_key, got)) == Counter(map(_row_key, exp))
    return GradeResult("sql_result", 1.0 if ok else 0.0, ok, {"query": query[:500], "rows": got[:20], "expected": exp},
                       None if ok else "failed_acceptance_criteria")


MAX_SQL_SETUP_CHARS = 200_000
MAX_SQL_ROWS = 10_000


def _sql_authorizer(action, *_args):
    # No ATTACH/DETACH: a setup script or query must not open or create database files.
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _row_key(row: list) -> tuple:
    """A row as a hashable key where equal numbers compare equal (1 and 1.0) but booleans,
    numbers, text and NULL stay distinct."""
    out = []
    for v in row:
        if isinstance(v, bool):
            out.append(("bool", v))
        elif isinstance(v, (int, float)):
            out.append(("num", round(float(v), 6)))
        elif v is None:
            out.append(("null", None))
        else:
            out.append(("text", str(v)))
    return tuple(out)


def word_count(output: str) -> int:
    return len(extract_final_answer(output).split())


DETERMINISTIC = {
    "exact_match": exact_match,
    "numeric": numeric,
    "json_schema": json_schema,
    "contains_all": contains_all,
    "sql_result": sql_result,
}
