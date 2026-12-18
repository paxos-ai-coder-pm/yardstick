"""Runs an experiment: creates its runs in a randomized order, executes them with
bounded concurrency, grades them, records cost, and honors pause, cancel and the
budget caps. Safe to call again after a crash: finished runs are skipped."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..agents.routing import participating_models
from ..agents.routing import resolve as resolve_route
from ..agents.runner import BudgetExhausted, run_architecture, task_text
from ..config import get_settings
from ..db import session_scope
from ..evaluation.engine import grade
from ..evaluation.judge import JUDGE_MAX_TOKENS, JUDGE_SYSTEM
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
from .pricing import (
    BudgetExceeded,
    Price,
    Reservation,
    cost_of,
    current_price,
    record_spend,
    reserve_spend,
    worst_case_input_tokens,
)

log = logging.getLogger("yardstick.executor")

FINAL_RUN_STATES = ("succeeded", "failed", "budget_exhausted", "cancelled")
FINAL_EXPERIMENT_STATES = ("completed", "cancelled", "failed", "budget_exhausted")


def now() -> datetime:
    return datetime.now(UTC)


def selected_tasks(db: Session, exp: Experiment) -> list[BenchmarkTask]:
    """The experiment's tasks. task_ids None means the whole split; a list (even an empty one)
    means exactly those tasks, so an empty selection selects nothing."""
    q = select(BenchmarkTask).where(BenchmarkTask.dataset_id == exp.dataset_id)
    ids = exp.config.get("task_ids")
    if ids is not None:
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
    seed = exp.config.get("seed")
    if seed is None:
        seed = random.randint(1, 10**9)
        # Assign a new dict: the JSON column doesn't track in-place changes, so mutating it would lose the seed.
        exp.config = {**exp.config, "seed": seed}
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


def _transition(experiment_id: int, from_states: tuple[str, ...], status: str, note: str = "") -> bool:
    """Move the experiment to `status` only if it is still in one of `from_states`, so a pause or
    cancel written by the API in the meantime is never overwritten. Returns whether it moved."""
    values: dict = {"status": status}
    if note:
        values["status_note"] = note
    if status in FINAL_EXPERIMENT_STATES:
        values["finished_at"] = now()
    with session_scope() as db:
        moved = db.execute(update(Experiment).where(Experiment.id == experiment_id, Experiment.status.in_(from_states))
                           .values(**values).execution_options(synchronize_session=False)).rowcount
        if moved and status in FINAL_EXPERIMENT_STATES:
            exp = db.get(Experiment, experiment_id)
            db.refresh(exp)
            if exp.data_source == "live":
                track(db, "experiment_completed", status=status, **experiment_outcome(db, exp))
            # Settle any recommendation this experiment was validating, now rather than on the next page view.
            from ..routers.optimize import finalize_validations

            finalize_validations(db, experiment_id)
    if moved:
        events.publish(experiment_id, {"type": "experiment_status", "status": status, "note": note})
    return bool(moved)


def _close_pending(experiment_id: int, status: str, failure_type: str | None = None) -> None:
    with session_scope() as db:
        db.execute(update(ExperimentRun).where(ExperimentRun.experiment_id == experiment_id,
                                               ExperimentRun.status == "pending")
                   .values(status=status, failure_type=failure_type))


def _fail_run(run_id: int, error: BaseException) -> None:
    """Record an unexpected error on the run it happened in, so the row doesn't stay "running"."""
    with session_scope() as db:
        run = db.get(ExperimentRun, run_id)
        if run is not None and run.status not in FINAL_RUN_STATES:
            run.status, run.success, run.failure_type = "failed", False, "tool_execution_failure"
            run.error = f"Internal error: {type(error).__name__}: {error}"[:1000]
            run.finished_at = now()


async def execute_experiment(experiment_id: int) -> None:
    with session_scope() as db:
        exp = db.get(Experiment, experiment_id)
        # Only queued work runs. A pause, cancel or finish recorded before the worker got here wins.
        if exp is None or exp.status not in ("queued", "running"):
            return
        ensure_runs(db, exp)
        exp.started_at = exp.started_at or now()
        db.flush()
        claimed = db.execute(update(Experiment).where(Experiment.id == experiment_id,
                                                      Experiment.status.in_(("queued", "running")))
                             .values(status="running").execution_options(synchronize_session=False)).rowcount
        if not claimed:
            return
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
            try:
                outcome = await execute_run(experiment_id, run_id)
            except Exception as e:  # noqa: BLE001 - one broken run must not strand the others
                log.exception("run %s of experiment %s failed", run_id, experiment_id)
                _fail_run(run_id, e)
                outcome = "failed"
            if outcome == "budget_exhausted":
                stop["reason"] = "budget_exhausted"

    await asyncio.gather(*(worker(r) for r in pending))

    # Decide the outcome from the stored status, which the API may have changed while runs were going.
    current = _status(experiment_id)
    if current == "cancelled":
        _close_pending(experiment_id, "cancelled")
        _transition(experiment_id, ("cancelled",), "cancelled")
    elif current == "paused":
        events.publish(experiment_id, {"type": "experiment_status", "status": "paused"})
    elif current != "running":
        return  # e.g. resumed (queued again) while this pass was finishing: the new job carries on
    elif stop["reason"] == "budget_exhausted":
        if _transition(experiment_id, ("running",), "budget_exhausted",
                       "Stopped: the experiment or monthly budget cap was reached."):
            _close_pending(experiment_id, "budget_exhausted", "budget_exhaustion")
    else:
        with session_scope() as db:
            left = db.execute(select(func.count()).where(ExperimentRun.experiment_id == experiment_id,
                                                         ExperimentRun.status.in_(("pending", "running")))).scalar_one()
        if not left:
            _transition(experiment_id, ("running",), "completed")


def reserve_judge_call(db: Session, judge: dict, task: BenchmarkTask, output: str, experiment_id: int | None,
                       experiment_limit: float | None) -> Reservation | None:
    """Hold the worst-case cost of one judge call against the caps. Raises BudgetExceeded if the
    judge has no price or the call could pass a cap. None when the judge is free (local)."""
    jp = current_price(db, judge["provider_key"], judge["model_id"])
    if jp is None:
        raise BudgetExceeded(f"The judge {judge['provider_key']}/{judge['model_id']} has no price; "
                             "paid grading is blocked until one is set.")
    tin = worst_case_input_tokens(JUDGE_SYSTEM, task_text(task.description, task.input_data), task.reference_answer,
                                  task.acceptance_criteria, output)
    worst = cost_of(jp, tin, JUDGE_MAX_TOKENS) or 0.0
    if worst <= 0:
        return None
    return reserve_spend(worst, experiment_id, experiment_limit)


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
            "id": task.id, "key": task.task_key, "text": task_text(task.description, task.input_data),
            "eval_method": task.eval_method,
            # The experiment's limit overrides the task default, because local models are slow.
            "max_time_s": int(exp.config.get("max_time_s") or task.max_time_s),
        }
        arm_label = arm.label + (f" → {route}" if route else "")
        jcfg_raw = exp.config.get("judge")
        exp_limit = exp.config.get("max_cost_usd")
    # Every model that writes part of the answer, so a judge among them is labeled self-judged.
    tested_models = participating_models(spec, model_id)
    events.publish(experiment_id, {"type": "run_started", "run_id": run_id, "arm": arm_label,
                                   "task": task_snapshot["key"], "spec": {
                                       "roles": [{"name": r["name"], "title": r.get("title", r["name"]),
                                                  "depends_on": r.get("depends_on", [])} for r in spec["roles"]],
                                       "stages": spec["stages"]}})

    provider = get_provider(provider_key)

    # Custom workflows can give an agent its own model on the arm's provider, so price per model.
    prices: dict[str, Price | None] = {model_id: price}

    def price_for(model: str) -> Price | None:
        if model not in prices:
            with session_scope() as db:
                prices[model] = current_price(db, provider_key, model)
        return prices[model]

    async def budget_check(model: str, est_in: int, max_out: int):
        """Before each agent call: the model the call actually uses must have a price, and its
        worst-case cost is held against the caps until the real cost is recorded."""
        p = price_for(model)
        if p is None:
            raise BudgetExhausted(f"{provider_key}/{model} has no price; paid runs are blocked until one is set.")
        worst = cost_of(p, est_in, max_out) or 0.0
        if worst <= 0:
            return None  # local model: no API fee to hold
        try:
            return reserve_spend(worst, experiment_id, exp_limit)
        except BudgetExceeded as e:
            raise BudgetExhausted(str(e)) from e

    def cost_fn(model: str, tin: int, tout: int, cached: int = 0):
        c = cost_of(price_for(model), tin, tout, cached)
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
                spec, task_snapshot["text"], provider, model_id,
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

    # A cancel that arrived during the agents' work stops the run before any (possibly paid) grading.
    cancelled_now = result is not None and result.status == "completed" and _status(experiment_id) == "cancelled"
    grading = None
    judge_block: str | None = None
    judge_hold: Reservation | None = None
    try:
        if result is not None and result.status == "completed" and not cancelled_now:
            jcfg = None
            if jcfg_raw:
                jcfg = {"provider": get_provider(jcfg_raw["provider_key"]), "provider_key": jcfg_raw["provider_key"],
                        "model_id": jcfg_raw["model_id"]}
            with session_scope() as db:
                task = db.get(BenchmarkTask, task_snapshot["id"])
                db.expunge(task)
                if jcfg_raw and task.eval_method == "judge":
                    try:
                        judge_hold = reserve_judge_call(db, jcfg_raw, task, result.final_output, experiment_id,
                                                        exp_limit)
                    except BudgetExceeded as e:
                        judge_block = str(e)
            if judge_block is None:
                grading = await grade(task, result.final_output, tested_models, jcfg)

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
                        output=s.output, input_tokens=s.input_tokens, output_tokens=s.output_tokens,
                        cost_usd=s.cost_usd, latency_ms=s.latency_ms, attempts=s.attempts, error=s.error,
                        failure_type=s.failure_type, cached_input_tokens=s.cached_input_tokens,
                        reasoning_tokens=s.reasoning_tokens, attempt_log=s.attempt_log,
                        started_offset_ms=s.started_offset_ms, finished_offset_ms=s.finished_offset_ms,
                        started_at=run_started + timedelta(milliseconds=s.started_offset_ms),
                        finished_at=run_started + timedelta(milliseconds=s.finished_offset_ms)))
                run.latency_ms = result.latency_ms
                run.input_tokens = result.input_tokens
                run.output_tokens = result.output_tokens
                run.cost_usd = result.cost_usd
                run.cost_verified = all(bool(p and p.verified) for p in prices.values())
                run.retries = result.retries
                run.final_output = result.final_output
                if cancelled_now:
                    run.status, run.success, run.failure_type, run.error = (
                        "cancelled", False, None, "Cancelled before grading")
                elif judge_block is not None:
                    run.status, run.success, run.failure_type, run.error = (
                        "budget_exhausted", False, "budget_exhaustion", f"Grading blocked: {judge_block}")
                elif result.status == "budget_exhausted":
                    run.status, run.success, run.failure_type, run.error = (
                        "budget_exhausted", False, "budget_exhaustion", result.error)
                elif result.status == "failed":
                    run.status, run.success, run.failure_type, run.error = (
                        "failed", False, result.failure_type, result.error)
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
    finally:
        # Released only after the judge's actual cost is in the ledger (store_grading records it).
        if judge_hold is not None:
            judge_hold.release()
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
