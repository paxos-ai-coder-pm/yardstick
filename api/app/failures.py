"""Failure classification.

Every failed run gets one type from the spec's taxonomy, plus where it happened, the
evidence it was classified from, a probable cause and a corrective action.

The evidence lines come only from recorded data: provider errors, the runner's step
records, grader output and judge scores. The probable cause is a rule-based reading of
that evidence and is labeled as such. An AI-written explanation, if the user asks for
one, is stored separately (FailureAnalysis.ai_explanation) and never mixed in here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .agents.runner import FINAL_RE
from .evaluation.graders import DETERMINISTIC

CLASSIFIER_VERSION = 3

# key -> (label, what it means, default corrective action)
TAXONOMY: dict[str, tuple[str, str, str]] = {
    "incorrect_reasoning": (
        "Incorrect reasoning", "The answer was well formed but wrong.",
        "Try a stronger model, or add a checker agent that re-derives the answer before the final one.",
    ),
    "hallucination": (
        "Hallucination", "The answer states things that aren't supported by the task or reference.",
        "Ground the prompt in the source material and add a fact-checking agent that rejects unsupported claims.",
    ),
    "incorrect_factual_information": (
        "Incorrect factual information", "The answer contradicts known facts or the reference.",
        "Supply the facts in the prompt, or use a model with better domain knowledge for this category.",
    ),
    "invalid_output_format": (
        "Invalid output format", "The output couldn't be parsed in the format the task asked for.",
        "State the format more strictly, give an example, or add a format-checking step before the final answer.",
    ),
    "context_overflow": (
        "Context overflow", "The input was longer than the model's context window.",
        "Shorten what agents pass to each other, summarize upstream outputs, or use a model with a larger context.",
    ),
    "tool_execution_failure": (
        "Tool execution failure", "A tool Yardstick runs (code sandbox or judge) failed, not the model under test.",
        "Check the sandbox or judge configuration and re-run. This failure says nothing about the model's quality.",
    ),
    "agent_communication_failure": (
        "Agent communication failure",
        "An earlier agent had a passing answer, but it was lost or changed on the way to the final answer.",
        "Tell the final agent to keep a correct upstream answer unless a checker shows it is wrong, and check "
        "that it receives every upstream output it needs.",
    ),
    "dependency_failure": (
        "Dependency failure", "An agent couldn't run because an agent it depends on failed.",
        "Fix the upstream agent's failure first, or make the downstream agent tolerate a missing input.",
    ),
    "infinite_loop": (
        "Infinite execution loop", "The run hit the call limit without finishing.",
        "Lower retries, simplify the workflow, or raise the call limit if the workflow legitimately needs more calls.",
    ),
    "timeout": (
        "Timeout", "A call, the run or the code under test took longer than its time limit.",
        "Raise the time limit, use a faster model, or reduce the number of sequential stages.",
    ),
    "api_error": (
        "API error", "The provider returned an error.",
        "Check the provider's status and the request settings, then re-run. Retries cover transient server errors.",
    ),
    "rate_limit": (
        "Rate limit", "The provider refused the request because of rate limits.",
        "Lower concurrency, add backoff, or raise the account's rate limit.",
    ),
    "budget_exhaustion": (
        "Budget exhaustion", "A spending cap stopped the run before it finished.",
        "Raise the cap if the spend is justified, or run fewer tasks, repetitions or agents.",
    ),
    "incomplete_task": (
        "Incomplete task", "The agent stopped before giving a complete answer.",
        "Raise max tokens per agent call, especially for reasoning models that spend tokens on hidden reasoning.",
    ),
    "failed_acceptance_criteria": (
        "Failed acceptance criteria", "The answer was readable but didn't meet the task's acceptance criteria.",
        "Compare the output with the criteria in the evidence; tighten the prompt or add a reviewer that checks them.",
    ),
}

LEGACY = {"invalid_format": "invalid_output_format", "failed_acceptance": "failed_acceptance_criteria"}

PROVIDER_TYPES = {"api_error", "rate_limit", "timeout", "context_overflow"}


def normalize(ft: str | None) -> str | None:
    if ft is None:
        return None
    return LEGACY.get(ft, ft)


def label(ft: str | None) -> str:
    ft = normalize(ft)
    return TAXONOMY[ft][0] if ft in TAXONOMY else (ft or "").replace("_", " ").capitalize()


@dataclass
class Classification:
    failure_type: str
    source: str  # provider | runner | grader | judge | communication | budget | simulated
    agent_role: str | None = None
    stage_index: int | None = None
    location: str = ""
    observed: list[str] = field(default_factory=list)
    probable_cause: str = ""
    corrective_action: str = ""

    def as_dict(self) -> dict:
        return {"failure_type": self.failure_type, "label": label(self.failure_type), "source": self.source,
                "agent_role": self.agent_role, "stage_index": self.stage_index, "location": self.location,
                "observed": self.observed, "probable_cause": self.probable_cause,
                "corrective_action": self.corrective_action}


def _get(o, k, default=None):
    return o.get(k, default) if isinstance(o, dict) else getattr(o, k, default)


def _title(role: str | None, titles: dict[str, str]) -> str:
    return titles.get(role or "", (role or "").replace("_", " ").title())


def _finish(c: Classification) -> Classification:
    _, meaning, action = TAXONOMY.get(c.failure_type, ("", "", ""))
    if not c.probable_cause:
        c.probable_cause = meaning
    if not c.corrective_action:
        c.corrective_action = action
    return c


def _clip(v, n: int = 160) -> str:
    s = str(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def classify(run, traces: list, evaluations: list, task, spec: dict | None = None) -> Classification | None:
    """Classify one finished run. Returns None for runs that didn't fail.

    `run`, `traces`, `evaluations` and `task` may be ORM objects or dicts with the same fields.
    """
    status = _get(run, "status")
    if status not in ("failed", "budget_exhausted"):
        return None
    titles = {r["name"]: r.get("title", r["name"]) for r in (spec or {}).get("roles", [])}
    recorded = normalize(_get(run, "failure_type"))
    error = _get(run, "error")

    if _get(run, "data_source") == "demo":
        return _finish(Classification(
            recorded or "failed_acceptance_criteria", "simulated",
            observed=["Simulated run: the demo data generator assigned this failure type. There is no real trace."],
        ))

    if _get(run, "data_source") == "imported":
        ex = _get(run, "extra") or {}
        if ex.get("source") == "LoLo":
            obs = [f"LoLo's runner {ex.get('decision') or 'discarded'} the change: {ex.get('metric_name') or 'metric'} "
                   f"{ex.get('metric')} against a best of {ex.get('best_so_far')}"
                   + (f", {ex.get('tests_passed')} of {ex.get('tests_total')} checks passing" if ex.get("tests_total") else "")]
            if error:
                obs.append(f"LoLo's notes: {_clip(error, 300)}")
            return _finish(Classification(
                "failed_acceptance_criteria", "imported", "builder", 0, location="LoLo builder (experiment kept or reverted)",
                observed=obs, probable_cause="The change did not improve the project's metric, so LoLo reverted it.",
                corrective_action="Read the notes for why; LoLo's own loop already reverted the change."))
        failed = next((t for t in traces if _get(t, "status") == "failed"), None)
        obs = [f"9to5 job ended with status {ex.get('status')}: {_clip(error or 'no error message', 300)}"]
        if failed is not None:
            obs.append(f"{_title(_get(failed, 'agent_role'), titles)}'s task ended without completing")
        return _finish(Classification(
            recorded or "incomplete_task", "imported", _get(failed, "agent_role") if failed else None,
            _get(failed, "stage_index") if failed else None,
            location=f"{_title(_get(failed, 'agent_role'), titles)} (9to5)" if failed else "9to5 job", observed=obs))

    if status == "budget_exhausted" or recorded == "budget_exhaustion":
        failed = next((t for t in traces if _get(t, "status") == "failed"), None)
        return _finish(Classification(
            "budget_exhaustion", "budget", _get(failed, "agent_role") if failed else None,
            _get(failed, "stage_index") if failed else None,
            location=f"{_title(_get(failed, 'agent_role'), titles)} (stage {_get(failed, 'stage_index') + 1})"
            if failed else "Before the run started",
            observed=[f"Runner: {error}" if error else "The run was stopped by a spending cap before it started."],
        ))

    ordered = sorted(traces, key=lambda t: (_get(t, "stage_index") or 0, _get(t, "step_index") or 0))
    failed = next((t for t in ordered if _get(t, "status") == "failed"), None)

    if not traces and recorded == "timeout":
        return _finish(Classification("timeout", "runner", location="Whole run",
                                      observed=[f"Runner: {error or 'run exceeded its time limit'}"]))

    if failed is not None:
        role = _get(failed, "agent_role")
        ft = normalize(_get(failed, "failure_type")) or _from_error(_get(failed, "error")) or recorded or "api_error"
        attempts = _get(failed, "attempts") or 1
        log = _get(failed, "attempt_log") or []
        obs = [f"{_title(role, titles)} failed after {attempts} attempt{'s' if attempts != 1 else ''}: "
               f"{_clip(_get(failed, 'error') or 'no error message', 300)}"]
        for a in log:
            if a.get("outcome") == "error":
                obs.append(f"Attempt {a.get('attempt')}: {a.get('failure_type')} — {_clip(a.get('error', ''), 200)}"
                           + (" (retried)" if a.get("retried") else ""))
            elif a.get("finish_reason") == "length":
                obs.append(f"Attempt {a.get('attempt')}: stopped at the output limit after {a.get('output_tokens')} "
                           f"tokens, {a.get('reasoning_tokens') or 0} of them hidden reasoning")
        others = [t for t in ordered if t is not failed and _get(t, "status") == "failed"]
        if others:
            obs.append("Also failed: " + "; ".join(
                f"{_title(_get(t, 'agent_role'), titles)} ({_clip(_get(t, 'error') or 'no message', 90)})" for t in others))
        upstream_failed = [d for d in (_get(failed, "depends_on") or [])
                           if any(_get(t, "agent_role") == d and _get(t, "status") == "failed" for t in traces)]
        if upstream_failed:
            ft = "dependency_failure"
            obs.append(f"Depends on {', '.join(_title(d, titles) for d in upstream_failed)}, which failed")
        c = Classification(ft, "provider" if ft in PROVIDER_TYPES else "runner", role, _get(failed, "stage_index"),
                           location=f"{_title(role, titles)} (stage {(_get(failed, 'stage_index') or 0) + 1})",
                           observed=obs)
        if ft == "incomplete_task" and any(a.get("finish_reason") == "length" for a in log):
            c.probable_cause = ("The agent used its whole output allowance before writing an answer"
                                + (", mostly on hidden reasoning." if any(a.get("reasoning_tokens") for a in log) else "."))
        if ft == "rate_limit" and attempts > 1:
            c.probable_cause = f"The provider kept refusing requests through {attempts} attempts."
        skipped_after = [t for t in ordered if (_get(t, "stage_index") or 0) > (_get(failed, "stage_index") or 0)]
        if not skipped_after and spec:
            later = [n for i, st in enumerate(spec.get("stages", [])) if i > (_get(failed, "stage_index") or 0) for n in st]
            if later:
                c.observed.append(f"The run stopped here; {len(later)} later agent{'s' if len(later) != 1 else ''} "
                                  "did not run")
        return _finish(c)

    # Every agent completed, so the failure is in the answer itself.
    primary = next((e for e in evaluations if _get(e, "dimension") == "primary"), None)
    details = (_get(primary, "details") or {}) if primary else {}
    method = _get(primary, "method") if primary else _get(task, "eval_method")
    final_role = (spec or {}).get("final_role")
    final_out = _get(run, "final_output") or ""
    loc_final = f"{_title(final_role, titles)} (final answer)" if final_role else "Final answer"

    if not final_out.strip():
        return _finish(Classification("incomplete_task", "runner", final_role, location=loc_final,
                                      observed=["The final agent returned no text."]))

    # Infrastructure failures in grading are not the model's fault.
    if recorded == "tool_execution_failure":
        return _finish(Classification("tool_execution_failure", "grader", location=f"Evaluation ({method})",
                                      observed=[f"{label(method)}: {_clip(details.get('error') or error, 300)}"]))

    # Agent communication: an intermediate agent produced a passing answer the final answer lost.
    if method in DETERMINISTIC and spec and len(spec.get("roles", [])) > 1:
        cfg = _get(task, "eval_config") or {}
        passing = []
        for t in ordered:
            if _get(t, "agent_role") == final_role or _get(t, "status") != "completed" or not _get(t, "output"):
                continue
            try:
                if DETERMINISTIC[method](_get(t, "output"), cfg).passed:
                    passing.append(_get(t, "agent_role"))
            except Exception:  # a grader choking on an intermediate output proves nothing
                continue
        if passing:
            names = ", ".join(_title(p, titles) for p in passing)
            return _finish(Classification(
                "agent_communication_failure", "communication", final_role, location=loc_final,
                observed=[f"{names}'s output passes the {label(method).lower()} grader",
                          f"{_title(final_role, titles)}'s final answer does not: {_answer_line(method, details)}"],
                probable_cause=f"A correct answer from {names} was lost or overridden by the final agent.",
            ))

    if recorded == "timeout":  # the generated code ran too long in the sandbox
        return _finish(Classification("timeout", "grader", final_role, location="Code sandbox",
                                      observed=[f"Unit tests: {_clip(details.get('error') or error, 300)}"],
                                      probable_cause="The submitted code didn't finish within the sandbox time "
                                                     "limit, often an infinite loop or a slow algorithm.",
                                      corrective_action="Ask for an efficient solution and add a checker that "
                                                        "looks for unbounded loops."))

    if recorded == "invalid_output_format":
        obs = [f"{label(method)} grader: {_clip(details.get('error') or details.get('extracted') or error, 300)}"]
        if method in ("exact_match", "numeric") and not FINAL_RE.search(final_out):
            obs.append("The reply has no 'FINAL ANSWER:' line")
        return _finish(Classification("invalid_output_format", "grader", final_role, location=loc_final, observed=obs))

    if method == "judge":
        scores = details.get("scores") or {}
        obs = [f"Judge ({_get(primary, 'evaluator_model') or 'model'}): "
               + ", ".join(f"{k.replace('_', ' ')} {v:g}/5" for k, v in scores.items())]
        if details.get("reason"):
            obs.append(f"Judge's stated reason: {_clip(details['reason'], 300)}")
        if details.get("max_words") and (details.get("word_count") or 0) > details["max_words"]:
            obs.append(f"{details['word_count']} words, over the {details['max_words']}-word limit")
            return _finish(Classification("failed_acceptance_criteria", "judge", final_role, location=loc_final,
                                          observed=obs, probable_cause="The answer was longer than the task allows."))
        for dim, ft in (("hallucination", "hallucination"), ("factual_consistency", "incorrect_factual_information"),
                        ("correctness", "incorrect_reasoning"), ("completeness", "incomplete_task")):
            if scores.get(dim) is not None and scores[dim] <= 2:
                return _finish(Classification(ft, "judge", final_role, location=loc_final, observed=obs,
                                              probable_cause=f"The judge scored {dim.replace('_', ' ')} "
                                                             f"{scores[dim]:g}/5, the lowest-scoring problem area."))
        return _finish(Classification("failed_acceptance_criteria", "judge", final_role, location=loc_final,
                                      observed=obs))

    obs = [f"{label(method)} grader: {_answer_line(method, details)}"]
    if method in ("numeric", "exact_match", "sql_result"):
        if method == "sql_result" and details.get("error"):
            obs = [f"SQL error: {_clip(details['error'], 200)}", f"Query: {_clip(details.get('query', ''), 200)}"]
        return _finish(Classification("incorrect_reasoning", "grader", final_role, location=loc_final, observed=obs,
                                      probable_cause="The answer was in the right format but the value was wrong, "
                                                     "which points to a reasoning or calculation error."))
    if method == "unit_tests":
        if details.get("results") is not None:
            bad = [r for r in details["results"] if not r.get("passed")]
            obs = [f"Unit tests: {details.get('passed')} of {details.get('total')} passed"]
            obs += [f"Failed: {_clip(r, 200)}" for r in bad[:3]]
        else:
            obs = [f"Unit tests: {_clip(details.get('error') or error, 400)}"]
    return _finish(Classification("failed_acceptance_criteria", "grader", final_role, location=loc_final,
                                  observed=obs))


def _from_error(text: str | None) -> str | None:
    """Failure type from a step's error text, for steps recorded before steps stored their own type."""
    t = (text or "").lower()
    if not t:
        return None
    if "output limit" in t or "empty response" in t:
        return "incomplete_task"
    if "call limit" in t:
        return "infinite_loop"
    if "http 429" in t or "rate limit" in t:
        return "rate_limit"
    if "timed out" in t or "timeout" in t:
        return "timeout"
    if "context" in t and ("length" in t or "window" in t or "too long" in t):
        return "context_overflow"
    if "budget" in t or "cap" in t:
        return "budget_exhaustion"
    if "http" in t:
        return "api_error"
    return None


def _answer_line(method: str | None, d: dict) -> str:
    if method in ("numeric", "exact_match"):
        return f"answered {_clip(d.get('extracted'), 80)!s}, expected {_clip(d.get('expected'), 80)!s}" + (
            f" (±{d['tolerance']:g})" if d.get("tolerance") else "")
    if method == "contains_all":
        missing = [k for k, ok in (d.get("terms") or {}).items() if not ok]
        return f"missing required content: {', '.join(missing)}" if missing else "required content missing"
    if method == "json_schema":
        wrong = [k for k, ok in (d.get("fields") or {}).items() if not ok]
        return f"wrong values for: {', '.join(wrong)}" if wrong else _clip(d.get("error", "schema mismatch"))
    if method == "sql_result":
        return f"returned {_clip(d.get('rows'), 120)}, expected {_clip(d.get('expected'), 120)}"
    return _clip(d.get("error") or d, 200)


def record_analysis(db, run) -> None:
    """Classify a finished run and store the result. Updates run.failure_type to the
    classified type so aggregates use it. Safe to call again: replaces the rule-based part
    and keeps any AI explanation."""
    from sqlalchemy import select

    from .models import FailureAnalysis

    db.refresh(run)
    spec = (run.arm.config_snapshot or {}).get("spec") if run.arm else None
    c = classify(run, list(run.traces), list(run.evaluations), run.task, spec)
    existing = db.execute(select(FailureAnalysis).where(FailureAnalysis.run_id == run.id)).scalar_one_or_none()
    if c is None:
        if existing is not None and existing.ai_explanation is None:
            db.delete(existing)
        return
    run.failure_type = c.failure_type
    if c.failure_type == "tool_execution_failure" and c.source == "grader" and run.evaluations:
        run.grading_confidence = "grading_failed"  # runs graded before this label existed
    fa = existing or FailureAnalysis(run_id=run.id)
    fa.failure_type, fa.source, fa.agent_role, fa.stage_index = c.failure_type, c.source, c.agent_role, c.stage_index
    fa.location, fa.observed = c.location, c.observed
    fa.probable_cause, fa.corrective_action = c.probable_cause, c.corrective_action
    fa.classifier_version = CLASSIFIER_VERSION
    if existing is None:
        db.add(fa)


def backfill(db, limit: int = 20000) -> int:
    """Classify failed runs that have no analysis yet, or an older classifier version."""
    from sqlalchemy import or_, select

    from .models import ExperimentRun, FailureAnalysis

    ids = db.execute(
        select(ExperimentRun.id).outerjoin(FailureAnalysis, FailureAnalysis.run_id == ExperimentRun.id)
        .where(ExperimentRun.status.in_(("failed", "budget_exhausted")),
               or_(FailureAnalysis.id.is_(None), FailureAnalysis.classifier_version < CLASSIFIER_VERSION))
        .limit(limit)
    ).scalars().all()
    for rid in ids:
        record_analysis(db, db.get(ExperimentRun, rid))
    # Runs recorded before skipped agents were handled counted a skip as -1 retries.
    from .models import ExecutionTrace

    # Distinct ids, not rows: Postgres can't compare JSON columns for DISTINCT.
    skipped = db.execute(select(ExecutionTrace.run_id).where(ExecutionTrace.status == "skipped").distinct()).scalars().all()
    for rid in skipped:
        run = db.get(ExperimentRun, rid)
        run.retries = sum(max(0, (t.attempts or 0) - 1) for t in run.traces)
    return len(ids)
