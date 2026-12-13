"""Runs an experiment: creates its runs in a randomized order, executes them with
bounded concurrency, grades them, records cost, and honors pause, cancel and the
budget caps. Safe to call again after a crash: finished runs are skipped."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..agents.routing import resolve as resolve_route
from ..agents.runner import BudgetExhausted, run_architecture
from ..config import get_settings
from ..db import session_scope
from ..evaluation.engine import grade
from ..failures import record_analysis
from ..product_analytics import experiment_outcome, track
from ..models import (
    AuditLog,
    BenchmarkTask,
    EvaluationResult,
    ExecutionTrace,
    Experiment,
    ExperimentArm,
    ExperimentRun,
)
from ..providers import get_provider
from . import events
from .pricing import cost_of, current_price, experiment_spend, get_budget, month_spend, record_spend

log = logging.getLogger("yardstick.executor")

FINAL_RUN_STATES = ("succeeded", "failed", "budget_exhausted", "cancelled")


def now() -> datetime:
    return datetime.now(UTC)


def selected_tasks(db: Session, exp: Experiment) -> list[BenchmarkTask]:
    q = select(BenchmarkTask).where(BenchmarkTask.dataset_id == exp.dataset_id)
    ids = exp.config.get("task_ids")
    if ids:
        q = q.where(BenchmarkTask.id.in_(ids))
    else:
        q = q.where(BenchmarkTask.split == exp.config.get("split", "dev"))
    return list(db.execute(q.order_by(BenchmarkTask.task_key)).scalars())


def ensure_runs(db: Session, exp: Experiment) -> None:
    """Create the run grid once. Order is shuffled with a recorded seed."""
    existing = db.execute(select(ExperimentRun.id).where(ExperimentRun.experiment_id == exp.id).limit(1)).first()
    if existing:
        return
    tasks = selected_tasks(db, exp)
    reps = int(exp.config.get("repetitions", 1))
    grid = [(arm, t, r) for arm in exp.arms for t in tasks for r in range(1, reps + 1)]
    seed = exp.config.setdefault("seed", random.randint(1, 10**9))
    if exp.config.get("randomize", True):
        random.Random(seed).shuffle(grid)
    for i, (arm, t, r) in enumerate(grid):
        db.add(ExperimentRun(experiment_id=exp.id, arm_id=arm.id, task_id=t.id, repetition=r, order_index=i,
                             data_source=exp.data_source))


def judge_config(exp: Experiment) -> dict | None:
    j = exp.config.get("judge")
    if not j:
        return None
    return {"provider": get_provider(j["provider_key"]), "provider_key": j["provider_key"], "model_id": j["model_id"]}


def _status(experiment_id: int) -> str:
    with session_scope() as db:
        return db.execute(select(Experiment.status).where(Experiment.id == experiment_id)).scalar_one()


def _set_status(experiment_id: int, status: str, note: str = "") -> None:
    with session_scope() as db:
        exp = db.get(Experiment, experiment_id)
        exp.status = status
        if note:
            exp.status_note = note
        if status in ("completed", "cancelled", "failed", "budget_exhausted"):
            exp.finished_at = now()
            if exp.data_source == "live":
                track(db, "experiment_completed", status=status, **experiment_outcome(db, exp))
    events.publish(experiment_id, {"type": "experiment_status", "status": status, "note": note})


async def execute_experiment(experiment_id: int) -> None:
    with session_scope() as db:
        exp = db.get(Experiment, experiment_id)
        if exp is None or exp.status in ("completed", "cancelled", "budget_exhausted"):
            return
        ensure_runs(db, exp)
        exp.status = "running"
        exp.started_at = exp.started_at or now()
        # Runs interrupted by a crash go back to pending.
        db.execute(update(ExperimentRun).where(ExperimentRun.experiment_id == exp.id,
                                               ExperimentRun.status == "running").values(status="pending"))
        concurrency = max(1, int(exp.config.get("concurrency", 1)))
        pending = list(db.execute(select(ExperimentRun.id).where(
            ExperimentRun.experiment_id == exp.id, ExperimentRun.status == "pending").order_by(
            ExperimentRun.order_index)).scalars())
    events.publish(experiment_id, {"type": "experiment_status", "status": "running"})

    sem = asyncio.Semaphore(concurrency)
    stop = {"reason": None}

    async def worker(run_id: int):
        async with sem:
            if stop["reason"]:
                return
            st = _status(experiment_id)
            if st != "running":
                stop["reason"] = st
                return
            outcome = await execute_run(experiment_id, run_id)
            if outcome == "budget_exhausted":
                stop["reason"] = "budget_exhausted"

    await asyncio.gather(*(worker(r) for r in pending))

    reason = stop["reason"]
    if reason == "budget_exhausted":
        with session_scope() as db:
            db.execute(update(ExperimentRun).where(ExperimentRun.experiment_id == experiment_id,
                                                   ExperimentRun.status == "pending").values(status="budget_exhausted",
                                                                                              failure_type="budget_exhaustion"))
        _set_status(experiment_id, "budget_exhausted", "Stopped: the experiment or monthly budget cap was reached.")
    elif reason == "cancelled":
        with session_scope() as db:
            db.execute(update(ExperimentRun).where(ExperimentRun.experiment_id == experiment_id,
                                                   ExperimentRun.status == "pending").values(status="cancelled"))
        _set_status(experiment_id, "cancelled")
    elif reason == "paused":
        events.publish(experiment_id, {"type": "experiment_status", "status": "paused"})
    else:
        _set_status(experiment_id, "completed")


async def execute_run(experiment_id: int, run_id: int) -> str:
    with session_scope() as db:
        run = db.get(ExperimentRun, run_id)
        arm: ExperimentArm = run.arm
        task: BenchmarkTask = run.task
        exp: Experiment = db.get(Experiment, experiment_id)
        # A routed configuration picks the architecture and model for this task.
        spec, provider_key, model_id, route = resolve_route(arm.config_snapshot["spec"], arm.provider_key,
                                                            arm.model_id, task)
        params = dict(exp.config.get("params", {}))
        run.status = "running"
        run.started_at = now()
        if route:
            run.extra = {**(run.extra or {}), "route": route, "routed_model": model_id, "routed_provider": provider_key}
        price = current_price(db, provider_key, model_id)
        task_snapshot = {
            "id": task.id, "key": task.task_key, "description": task.description,
            # The experiment's limit overrides the task default, because local models are slow.
            "max_time_s": int(exp.config.get("max_time_s") or task.max_time_s),
        }
        arm_label = arm.label + (f" → {route}" if route else "")
        jcfg_raw = exp.config.get("judge")
        exp_limit = exp.config.get("max_cost_usd")
    events.publish(experiment_id, {"type": "run_started", "run_id": run_id, "arm": arm_label,
                                   "task": task_snapshot["key"], "spec": {
                                       "roles": [{"name": r["name"], "title": r.get("title", r["name"]),
                                                  "depends_on": r.get("depends_on", [])} for r in spec["roles"]],
                                       "stages": spec["stages"]}})

    provider = get_provider(provider_key)

    async def budget_check():
        if price is None or (price.input_per_mtok == 0 and price.output_per_mtok == 0):
            if price is None:
                raise BudgetExhausted("Model has no price; paid runs are blocked until one is set.")
            return
        with session_scope() as db:
            b = get_budget(db)
            spent = experiment_spend(db, experiment_id)
            if exp_limit is not None and spent >= exp_limit:
                raise BudgetExhausted(f"This experiment's ${exp_limit:.2f} spending limit reached")
            if spent >= b.experiment_cap_usd:
                raise BudgetExhausted(f"Experiment cap of ${b.experiment_cap_usd:.2f} reached")
            if month_spend(db) >= b.monthly_cap_usd:
                raise BudgetExhausted(f"Monthly cap of ${b.monthly_cap_usd:.2f} reached")

    # Custom workflows can give an agent its own model on the arm's provider, so price per model.
    prices = {model_id: price}

    def cost_fn(model: str, tin: int, tout: int, cached: int = 0):
        if model not in prices:
            with session_scope() as db:
                prices[model] = current_price(db, provider_key, model)
        c = cost_of(prices[model], tin, tout, cached)
        if c:
            with session_scope() as db:
                record_spend(db, c, "experiment", experiment_id, run_id)
        return c

    def should_stop() -> bool:
        return _status(experiment_id) == "cancelled"

    def on_event(ev: dict):
        events.publish(experiment_id, {**ev, "run_id": run_id})

    max_time = task_snapshot["max_time_s"]
    timeout_note = ""
    try:
        result = await asyncio.wait_for(
            run_architecture(
                spec, task_snapshot["description"], provider, model_id,
                temperature=float(params.get("temperature", 0.2)),
                max_tokens=int(params.get("max_tokens", 512)),
                top_p=params.get("top_p"),
                timeout_s=float(params.get("timeout_s", 300)),
                max_retries=int(params.get("max_retries", 2)),
                cost_fn=cost_fn, budget_check=budget_check, on_event=on_event, should_stop=should_stop,
            ),
            timeout=float(max_time),
        )
    except TimeoutError:
        result = None
        timeout_note = f"Run exceeded its {max_time}s time limit"

    grading = None
    if result is not None and result.status == "completed":
        jcfg = None
        if jcfg_raw:
            jcfg = {"provider": get_provider(jcfg_raw["provider_key"]), "provider_key": jcfg_raw["provider_key"],
                    "model_id": jcfg_raw["model_id"]}
        with session_scope() as db:
            task = db.get(BenchmarkTask, task_snapshot["id"])
            db.expunge(task)
        grading = await grade(task, result.final_output, model_id, jcfg)

    with session_scope() as db:
        run = db.get(ExperimentRun, run_id)
        run.finished_at = now()
        run_started = run.started_at or run.finished_at
        if run_started.tzinfo is None:
            run_started = run_started.replace(tzinfo=UTC)
        if result is None:
            run.status, run.success, run.failure_type, run.error = "failed", False, "timeout", timeout_note
            run.latency_ms = float(task_snapshot["max_time_s"]) * 1000
        else:
            for s in result.steps:
                db.add(ExecutionTrace(
                    run_id=run_id, agent_role=s.role, stage_index=s.stage_index, step_index=s.step_index,
                    status=s.status, model=s.model, depends_on=s.depends_on, input_messages=s.messages,
                    output=s.output, input_tokens=s.input_tokens, output_tokens=s.output_tokens, cost_usd=s.cost_usd,
                    latency_ms=s.latency_ms, attempts=s.attempts, error=s.error, failure_type=s.failure_type,
                    cached_input_tokens=s.cached_input_tokens, reasoning_tokens=s.reasoning_tokens,
                    attempt_log=s.attempt_log, started_offset_ms=s.started_offset_ms,
                    finished_offset_ms=s.finished_offset_ms,
                    started_at=run_started + timedelta(milliseconds=s.started_offset_ms),
                    finished_at=run_started + timedelta(milliseconds=s.finished_offset_ms)))
            run.latency_ms = result.latency_ms
            run.input_tokens = result.input_tokens
            run.output_tokens = result.output_tokens
            run.cost_usd = result.cost_usd
            run.cost_verified = bool(price and price.verified)
            run.retries = result.retries
            run.final_output = result.final_output
            if result.status == "budget_exhausted":
                run.status, run.success, run.failure_type, run.error = (
                    "budget_exhausted", False, "budget_exhaustion", result.error)
            elif result.status == "failed":
                run.status, run.success, run.failure_type, run.error = "failed", False, result.failure_type, result.error
                if result.failure_type == "cancelled":
                    run.status, run.failure_type = "cancelled", None
            else:
                store_grading(db, run, grading, (jcfg_raw or {}).get("provider_key"), experiment_id)
        db.flush()
        record_analysis(db, run)
        status, success, ftype = run.status, run.success, run.failure_type
        outcome = run.status
        summary = {"latency_ms": run.latency_ms, "cost_usd": run.cost_usd, "quality": run.quality_score,
                   "tokens": run.input_tokens + run.output_tokens}
    events.publish(experiment_id, {"type": "run_finished", "run_id": run_id, "status": status, "success": success,
                                   "failure_type": ftype, **summary})
    return outcome


def store_grading(db: Session, run: ExperimentRun, g, judge_provider_key: str | None, experiment_id: int) -> None:
    """Write a grading result onto a run. A grading that broke (judge or sandbox failure) is
    marked "grading_failed" so headline metrics leave it out: it says nothing about the model."""
    run.success = g.success
    run.quality_score = g.quality
    run.grading_confidence = "grading_failed" if g.primary.failure_type == "tool_execution_failure" else g.confidence
    run.status = "succeeded" if g.success else "failed"
    run.failure_type = None if g.success else (g.primary.failure_type or "failed_acceptance_criteria")
    run.error = None if g.success else str(g.primary.details.get("error", ""))[:1000] or None
    db.add(EvaluationResult(run_id=run.id, method=g.primary.method, dimension="primary",
                            score=g.primary.score, passed=g.primary.passed, confidence=run.grading_confidence,
                            evaluator_model=g.judge_model, details=g.primary.details))
    for dim, score in g.judge_scores.items():
        db.add(EvaluationResult(run_id=run.id, method="judge", dimension=dim, score=score,
                                confidence=g.confidence, evaluator_model=g.judge_model))
    for dim, score in g.extras:
        db.add(EvaluationResult(run_id=run.id, method="semantic", dimension=dim, score=score,
                                confidence="deterministic", evaluator_model=get_settings().default_embedding_model,
                                details={} if score is not None else {"note": "embedding model unavailable"}))
    if g.judge_model and any(g.judge_tokens) and judge_provider_key:
        jp = current_price(db, judge_provider_key, g.judge_model)
        record_spend(db, cost_of(jp, *g.judge_tokens), "judge", experiment_id, run.id)


def queue_experiment(db: Session, exp: Experiment) -> None:
    from ..models import Job

    exp.status = "queued"
    db.add(Job(kind="run_experiment", payload={"experiment_id": exp.id}))
    db.add(AuditLog(action="experiment.start", entity="experiment", entity_id=exp.id,
                    details={"estimate_cost": (exp.estimate or {}).get("cost_usd")}))
