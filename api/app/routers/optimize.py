"""Optimization engine, recommendations, bottlenecks and autonomous optimization runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import autonomous as auto
from ..analytics import load_runs, run_metrics
from ..db import get_db
from ..experiments.pricing import get_budget
from ..product_analytics import change_properties, track
from ..models import (
    AgentConfiguration,
    AuditLog,
    AutonomousRun,
    BenchmarkTask,
    Dataset,
    Experiment,
    Job,
    OptimizationRecommendation,
)
from ..optimizer import analyze, create_routed_config
from ..stats import paired_improvement, paired_tests

router = APIRouter(prefix="/api", tags=["optimization"])


class Constraints(BaseModel):
    min_quality: float | None = Field(None, ge=0, le=1)
    min_success_rate: float | None = Field(None, ge=0, le=1)
    max_cost_per_success_usd: float | None = Field(None, ge=0)
    max_execution_time_s: float | None = Field(None, ge=0)
    max_p95_latency_s: float | None = Field(None, ge=0)
    monthly_budget_usd: float | None = Field(None, ge=0)
    preferred_providers: list[str] = []
    local_only: bool = False


class AnalyzeBody(BaseModel):
    source: str = Field("live", pattern="^(demo|live)$")
    constraints: Constraints = Constraints()
    objective: str = Field("balanced", pattern="^(balanced|min_cost|max_quality|min_latency|max_success)$")
    experiment_ids: list[int] | None = None
    current: dict | None = None
    monthly_volume: float = Field(10_000, ge=1, le=10_000_000)


@router.post("/optimizer/analyze")
def run_analysis(body: AnalyzeBody, db: Session = Depends(get_db)):
    c = body.constraints.model_dump()
    if not c["local_only"]:
        c.pop("local_only")
    out = analyze(db, body.source, c, body.objective, body.experiment_ids, body.current, body.monthly_volume)
    db.add(AuditLog(action="optimizer.analyze", entity="recommendation",
                    details={"source": body.source, "recommendations": len(out.get("recommendations", []))}))
    db.commit()
    return out


def _validation(db: Session, r: OptimizationRecommendation) -> dict | None:
    if not r.validation_experiment_id:
        return None
    e = db.get(Experiment, r.validation_experiment_id)
    if e is None:
        return None
    out = {"experiment_id": e.id, "experiment_status": e.status}
    if e.status in ("failed", "cancelled", "budget_exhausted"):
        # The validation never finished: reopen the recommendation so it can be validated again or dismissed.
        if r.status == "validating":
            r.status = "open"
        out["note"] = f"The validation experiment ended {e.status.replace('_', ' ')}; validate again or dismiss."
        return out
    if e.status != "completed" or len(e.arms) < 2:
        return out
    cc = r.constraints_check or {}
    objective = cc.get("objective", "min_cost")
    metric = OBJECTIVE_METRIC.get(objective, "cost_per_success")
    split = (e.config or {}).get("split", "holdout")
    where = "holdout" if split == "holdout" else "development"
    runs = load_runs(db, e.data_source, {"experiment_id": e.id})
    base = [x for x in runs if x["arm_id"] == e.arms[0].id]
    cand = [x for x in runs if x["arm_id"] == e.arms[1].id]
    change = paired_improvement(base, cand, metric)
    cost = change if metric == "cost_per_success" else paired_improvement(base, cand, "cost_per_success")
    tests = paired_tests(base, cand)
    cm = run_metrics(cand)
    cand_cfg = {"provider_key": e.arms[1].provider_key, "agent_configuration_id": e.arms[1].agent_configuration_id}
    broken = auto._constraints_ok(cm, cc.get("limits") or {}, auto._providers(db, cand_cfg), cc.get("monthly_volume"))
    worse = tests["success"]["verdict"] == "significant" and (tests["success"]["diff"] or 0) < 0
    better = change["improvement_pct"] is not None and change["improvement_pct"] > 0
    holds = better and not worse and not broken
    label = auto.METRIC_LABEL[metric]
    out.update({"measured": {"cost_change": cost, "objective_change": change, "objective": objective,
                             "split": split, "tests": tests, "candidate_success_rate": cm["success_rate"],
                             "baseline_success_rate": run_metrics(base)["success_rate"]},
                "verdict": "validated" if holds else "not validated",
                "reason": (f"Better {label} on the {where} tasks with no significant loss of success." if holds else
                           "; ".join(broken) if broken else "Success was significantly lower." if worse else
                           f"No better {label} on the {where} tasks."),
                "insufficient_sample": change["insufficient_sample"]})
    new_status = "validated" if holds else "rejected"
    if r.status != new_status:
        r.status = new_status
        track(db, "recommendation_validated", recommendation_id=r.id, strategy=r.strategy, verdict=out["verdict"],
              experiment_id=e.id, tasks=cost.get("tasks"), insufficient_sample=cost["insufficient_sample"],
              **change_properties(run_metrics(base), cm, cost))
    return out


OBJECTIVE_METRIC = {"balanced": "cost_per_success", "min_cost": "cost_per_success", "max_quality": "quality",
                    "min_latency": "latency_p95", "max_success": "success_rate"}


def finalize_validations(db: Session, experiment_id: int) -> None:
    """Settle the recommendations a finished validation experiment was testing. Called when the
    experiment finishes, so the outcome doesn't wait for someone to open the recommendations page."""
    for r in db.execute(select(OptimizationRecommendation).where(
            OptimizationRecommendation.validation_experiment_id == experiment_id)).scalars():
        _validation(db, r)


def _rec_dict(db: Session, r: OptimizationRecommendation) -> dict:
    validation = _validation(db, r)  # may update r.status, so it runs first
    return {"id": r.id, "title": r.title, "strategy": r.strategy, "status": r.status, "data_source": r.data_source,
            "current_configuration": r.current_configuration, "recommended_configuration": r.recommended_configuration,
            "evidence": r.evidence, "predicted": {k: v for k, v in (r.predicted or {}).items() if k != "action"},
            "action": (r.predicted or {}).get("action") or {},
            "expected_cost_reduction_pct": r.expected_cost_reduction_pct,
            "expected_quality_impact": r.expected_quality_impact, "expected_latency_impact": r.expected_latency_impact,
            "sample_size": r.sample_size, "uncertainty": r.uncertainty, "risks": r.risks,
            "validation_experiment": r.validation_experiment, "constraints_check": r.constraints_check,
            "validation": validation, "analysis_id": r.analysis_id, "created_at": r.created_at.isoformat()}


@router.get("/recommendations")
def recommendations(source: str = Query("live", pattern="^(demo|live)$"), db: Session = Depends(get_db)):
    rows = db.execute(select(OptimizationRecommendation).where(OptimizationRecommendation.data_source == source,
                                                               OptimizationRecommendation.status != "dismissed")
                      .order_by(OptimizationRecommendation.id.desc())).scalars().all()
    out = [_rec_dict(db, r) for r in rows]
    db.commit()
    return out


class ValidateBody(BaseModel):
    repetitions: int = Field(1, ge=1, le=10)
    split: str = Field("holdout", pattern="^(dev|holdout)$")


@router.post("/recommendations/{rid}/validate")
def validate(rid: int, body: ValidateBody = ValidateBody(), db: Session = Depends(get_db)):
    """Create the recommended validation experiment as a draft: current vs recommended on the holdout split.
    It goes through the usual estimate, caps and confirmation when started."""
    from .experiments import ExperimentBody, create

    r = db.get(OptimizationRecommendation, rid)
    if r is None:
        raise HTTPException(404, "Recommendation not found")
    if r.data_source != "live":
        raise HTTPException(400, "Demo recommendations are simulated and can't be validated.")
    action = (r.predicted or {}).get("action") or {}
    if action.get("type") not in ("validate", "routing"):
        raise HTTPException(400, "This recommendation changes something an experiment can't test directly; "
                                 "follow its validation plan instead.")
    cur = action["current"]
    if action["type"] == "routing":
        cfg = create_routed_config(db, action)
        cand = {"agent_configuration_id": cfg.id, "provider_key": "routed", "model_id": "routed"}
    else:
        cand = action["candidate"]
    # Validate on the dataset the evidence came from, not always the built-in one.
    ds_id = action.get("dataset_id")
    ds = db.get(Dataset, ds_id) if ds_id else db.execute(select(Dataset).where(Dataset.source == "builtin")).scalars().first()
    if ds is None:
        raise HTTPException(400, "The dataset this recommendation was measured on no longer exists.")
    has_split = db.execute(select(BenchmarkTask.id).where(BenchmarkTask.dataset_id == ds.id,
                                                          BenchmarkTask.split == body.split).limit(1)).first()
    if not has_split:
        raise HTTPException(400, f"{ds.name} has no {body.split} tasks to validate on.")
    exp = create(ExperimentBody(
        name=f"Validate: {r.title}", description=f"Validates recommendation {r.id}: {r.recommended_configuration}",
        hypothesis=f"{r.recommended_configuration} is cheaper per successful task than {r.current_configuration} "
                   "on unseen tasks without losing success.",
        dataset_id=ds.id, split=body.split, repetitions=body.repetitions, concurrency=4,
        arms=[{**cur, "is_baseline": True}, {**cand, "is_baseline": False}],
        params={"max_tokens": 2000, "temperature": 0.2, "max_retries": 2, "timeout_s": 300}), db)
    r.status, r.validation_experiment_id = "validating", exp["id"]
    track(db, "recommendation_accepted", recommendation_id=r.id, strategy=r.strategy, experiment_id=exp["id"])
    db.commit()
    return exp


@router.post("/recommendations/{rid}/dismiss")
def dismiss(rid: int, db: Session = Depends(get_db)):
    r = db.get(OptimizationRecommendation, rid)
    if r is None:
        raise HTTPException(404, "Recommendation not found")
    r.status = "dismissed"
    track(db, "recommendation_dismissed", recommendation_id=r.id, strategy=r.strategy)
    db.commit()
    return {"dismissed": rid}


@router.get("/experiments/{eid}/bottlenecks")
def experiment_bottlenecks(eid: int, arm_id: int | None = None, db: Session = Depends(get_db)):
    if db.get(Experiment, eid) is None:
        raise HTTPException(404, "Experiment not found")
    return auto.bottlenecks(db, eid, arm_id)


# ---------------------------------------------------------------- autonomous runs

class Goal(BaseModel):
    metric: str = Field("cost_per_success", pattern="^(cost_per_success|success_rate|quality|latency_p95)$")
    target_pct: float = Field(30, gt=0, le=1000)
    step_target_pct: float | None = Field(None, gt=0, le=1000)


class ConfigRef(BaseModel):
    agent_configuration_id: int
    provider_key: str = Field(max_length=50)
    model_id: str = Field(max_length=200)


class AutoBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    goal: Goal = Goal()
    constraints: Constraints = Constraints()
    baseline: ConfigRef
    models: list[ConfigRef] = []  # agent_configuration_id ignored; provider and model are the options
    agent_configuration_ids: list[int] = []
    max_tokens_options: list[int] = []
    max_retries_options: list[int] = []
    params: dict = {"max_tokens": 2000, "temperature": 0.2, "max_retries": 2, "timeout_s": 300}
    dataset_id: int | None = None
    dev_task_ids: list[int] | None = None
    repetitions: int = Field(1, ge=1, le=5)
    max_spend_usd: float = Field(0.5, gt=0, le=20)
    max_iterations: int = Field(4, ge=1, le=20)
    max_minutes: float = Field(60, gt=0, le=24 * 60)
    patience: int = Field(2, ge=1, le=10)


def _auto_dict(db: Session, r: AutonomousRun, full: bool = True) -> dict:
    d = {"id": r.id, "name": r.name, "status": r.status, "goal": r.goal, "constraints": r.constraints,
         "baseline": r.baseline, "current_version": r.current_version, "spent_usd": r.spent_usd,
         "stop_reason": r.stop_reason, "stop_requested": r.stop_requested, "settings": r.settings,
         "created_at": r.created_at.isoformat(), "started_at": r.started_at.isoformat() if r.started_at else None,
         "finished_at": r.finished_at.isoformat() if r.finished_at else None,
         "iterations_done": sum(1 for i in (r.iterations or []) if i.get("kind") == "candidate"),
         "accepted": sum(1 for i in (r.iterations or []) if i.get("status") == "accepted"),
         "holdout_status": (r.holdout or {}).get("status")}
    if full:
        d.update({"search_space": r.search_space, "versions": r.versions, "iterations": r.iterations, "holdout": r.holdout,
                  "baseline_label": auto.describe({**r.baseline, "params": r.baseline.get("params", {})}, db)})
    return d


@router.get("/autonomous")
def list_auto(db: Session = Depends(get_db)):
    return [_auto_dict(db, r, full=False) for r in db.execute(select(AutonomousRun).order_by(AutonomousRun.id.desc())).scalars()]


@router.post("/autonomous")
def create_auto(body: AutoBody, db: Session = Depends(get_db)):
    if db.get(AgentConfiguration, body.baseline.agent_configuration_id) is None:
        raise HTTPException(404, "Baseline configuration not found")
    for cid in body.agent_configuration_ids:
        if db.get(AgentConfiguration, cid) is None:
            raise HTTPException(404, f"Configuration {cid} not found")
    if not (body.models or body.agent_configuration_ids or body.max_tokens_options or body.max_retries_options):
        raise HTTPException(422, "Give the optimizer something to try: models, architectures, max tokens or retries.")
    ds_id = body.dataset_id or db.execute(select(Dataset.id).where(Dataset.source == "builtin")).scalars().first()
    if body.constraints.monthly_budget_usd is not None:
        raise HTTPException(422, "An autonomous run has no production volume, so it can't check a monthly budget. "
                                 "Use the optimizer, which takes a monthly volume, or set a cost-per-success limit.")
    if body.dev_task_ids is not None:
        if not body.dev_task_ids:
            raise HTTPException(422, "Select at least one development task, or leave the selection out for all.")
        rows = dict(db.execute(select(BenchmarkTask.id, BenchmarkTask.split).where(
            BenchmarkTask.dataset_id == ds_id, BenchmarkTask.id.in_(body.dev_task_ids))).all())
        unknown = sorted(set(body.dev_task_ids) - set(rows))
        if unknown:
            raise HTTPException(422, f"Tasks not in the dataset: {', '.join(map(str, unknown[:20]))}")
        hold = sorted(i for i, sp in rows.items() if sp != "dev")
        if hold:
            # Holdout tasks must stay unseen until the final validation.
            raise HTTPException(422, f"Development tasks can't include holdout tasks: {', '.join(map(str, hold[:20]))}")
    params = body.params
    r = AutonomousRun(
        name=body.name, status="draft",
        goal={k: v for k, v in body.goal.model_dump().items() if v is not None},
        # Drop only unset values. A limit of 0 is a real limit (0 == False in Python, so test explicitly).
        constraints={k: v for k, v in body.constraints.model_dump().items()
                     if v is not None and v != [] and v is not False},
        baseline={**body.baseline.model_dump(), "params": params},
        search_space={"models": [{"provider_key": m.provider_key, "model_id": m.model_id} for m in body.models],
                      "agent_configuration_ids": body.agent_configuration_ids,
                      "max_tokens": body.max_tokens_options, "max_retries": body.max_retries_options},
        settings={"dataset_id": ds_id, "dev_task_ids": body.dev_task_ids, "repetitions": body.repetitions,
                  "max_spend_usd": body.max_spend_usd, "max_iterations": body.max_iterations,
                  "max_minutes": body.max_minutes, "patience": body.patience, "params": params, "concurrency": 4},
        iterations=[], versions=[])
    db.add(r)
    db.flush()
    db.add(AuditLog(action="autonomous.create", entity="autonomous_run", entity_id=r.id))
    db.commit()
    d = _auto_dict(db, r)
    d["estimate"] = auto.plan_estimate(db, r)
    return d


def _get_auto(db: Session, aid: int) -> AutonomousRun:
    r = db.get(AutonomousRun, aid)
    if r is None:
        raise HTTPException(404, "Autonomous run not found")
    return r


@router.get("/autonomous/{aid}")
def get_auto(aid: int, db: Session = Depends(get_db)):
    r = _get_auto(db, aid)
    d = _auto_dict(db, r)
    if r.status == "draft":
        d["estimate"] = auto.plan_estimate(db, r)
    return d


class StartBody(BaseModel):
    confirm: bool = False


@router.post("/autonomous/{aid}/start")
def start_auto(aid: int, body: StartBody = StartBody(), db: Session = Depends(get_db)):
    r = _get_auto(db, aid)
    if r.status != "draft":
        raise HTTPException(409, f"Autonomous run is {r.status}")
    budget = get_budget(db)
    cap = float(r.settings["max_spend_usd"])
    est = auto.plan_estimate(db, r)
    if est.get("blocked"):
        raise HTTPException(409, {"message": "Blocked by the budget rules: " + " ".join(est["blocked"]), "estimate": est})
    if est["baseline_usd"] > cap:
        raise HTTPException(409, {"message": f"The baseline alone is estimated at ${est['baseline_usd']:.2f}, over the "
                                             f"${cap:.2f} spend limit.", "estimate": est})
    if cap > budget.confirm_threshold_usd and not body.confirm:
        raise HTTPException(409, {"message": f"This run may spend up to ${cap:.2f}, above your "
                                             f"${budget.confirm_threshold_usd:.2f} confirmation threshold.",
                                  "needs_confirmation": True, "estimate": est})
    r.status = "queued"
    db.add(Job(kind="autonomous_run", payload={"run_id": r.id}))
    db.add(AuditLog(action="autonomous.start", entity="autonomous_run", entity_id=r.id, details={"cap": cap}))
    track(db, "autonomous_started", autonomous_run_id=r.id, spend_limit_usd=cap)
    db.commit()
    return _auto_dict(db, r)


@router.post("/autonomous/{aid}/stop")
def stop_auto(aid: int, db: Session = Depends(get_db)):
    r = _get_auto(db, aid)
    if r.status not in ("queued", "running"):
        raise HTTPException(409, f"Autonomous run is {r.status}")
    r.stop_requested = True
    # Cancel the experiment in progress so the loop notices quickly.
    for e in db.execute(select(Experiment).where(Experiment.status.in_(("draft", "queued", "running", "paused")))).scalars():
        if (e.config or {}).get("autonomous_run_id") == r.id:
            e.status = "cancelled"
    db.commit()
    return _auto_dict(db, r)


class RollbackBody(BaseModel):
    version: int = Field(ge=1)


@router.post("/autonomous/{aid}/rollback")
def rollback_auto(aid: int, body: RollbackBody, db: Session = Depends(get_db)):
    r = _get_auto(db, aid)
    if r.status in ("queued", "running"):
        raise HTTPException(409, "Stop the run before rolling back.")
    try:
        auto.rollback(db, r, body.version)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    db.commit()
    return _auto_dict(db, r)
