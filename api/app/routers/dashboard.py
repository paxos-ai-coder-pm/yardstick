from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import distinct, select
from sqlalchemy.orm import Session

from ..analytics import dashboard
from ..db import get_db
from ..models import AgentConfiguration, BenchmarkTask, Experiment, ExperimentArm, ExperimentRun

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
def get_dashboard(
    source: str = Query("demo", pattern="^(demo|live|imported)$"),
    date_from: str | None = None,
    date_to: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    architecture: str | None = None,
    experiment_id: int | None = None,
    category: str | None = None,
    difficulty: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    f = {k: v for k, v in dict(date_from=date_from, date_to=date_to, provider=provider, model=model,
                                architecture=architecture, experiment_id=experiment_id, category=category,
                                difficulty=difficulty, status=status).items() if v}
    return dashboard(db, source, f)


@router.get("/dashboard/filters")
def filter_options(source: str = Query("demo", pattern="^(demo|live|imported)$"), db: Session = Depends(get_db)):
    base = (select(ExperimentArm).join(Experiment).where(Experiment.data_source == source))
    arms = list(db.execute(base).scalars())
    exps = list(db.execute(select(Experiment.id, Experiment.name).where(Experiment.data_source == source)
                           .order_by(Experiment.created_at.desc())))
    cats = sorted(c for (c,) in db.execute(select(distinct(BenchmarkTask.category))))
    archs = sorted({a.agent_configuration.architecture for a in arms})
    has_live = db.execute(select(ExperimentRun.id).where(ExperimentRun.data_source == "live").limit(1)).first()
    return {
        "providers": sorted({a.provider_key for a in arms}),
        "models": sorted({a.model_id for a in arms}),
        "architectures": archs,
        "experiments": [{"id": i, "name": n} for i, n in exps],
        "categories": cats,
        "difficulties": ["beginner", "intermediate", "advanced", "expert"],
        "statuses": ["succeeded", "failed", "budget_exhausted", "cancelled"],
        "has_live_data": bool(has_live),
    }


@router.get("/evaluations")
def evaluations(source: str = Query("live", pattern="^(demo|live|imported)$"), limit: int = 200, db: Session = Depends(get_db)):
    from ..models import EvaluationResult

    rows = db.execute(
        select(EvaluationResult, ExperimentRun, BenchmarkTask, ExperimentArm)
        .join(ExperimentRun, ExperimentRun.id == EvaluationResult.run_id)
        .join(BenchmarkTask, BenchmarkTask.id == ExperimentRun.task_id)
        .join(ExperimentArm, ExperimentArm.id == ExperimentRun.arm_id)
        .where(ExperimentRun.data_source == source, EvaluationResult.dimension == "primary")
        .order_by(EvaluationResult.id.desc()).limit(min(limit, 1000))
    ).all()
    by_method: dict[str, dict] = {}
    items = []
    for ev, run, task, arm in rows:
        m = by_method.setdefault(ev.method, {"method": ev.method, "runs": 0, "passed": 0, "score_sum": 0.0})
        m["runs"] += 1
        m["passed"] += bool(ev.passed)
        m["score_sum"] += ev.score or 0.0
        items.append({"run_id": run.id, "experiment_id": run.experiment_id, "task_key": task.task_key,
                      "task_name": task.name, "arm": arm.label, "method": ev.method, "score": ev.score,
                      "passed": ev.passed, "confidence": ev.confidence, "evaluator_model": ev.evaluator_model,
                      "created_at": ev.created_at.isoformat()})
    summary = [{"method": k, "runs": v["runs"], "pass_rate": v["passed"] / v["runs"],
                "mean_score": v["score_sum"] / v["runs"]} for k, v in by_method.items()]
    return {"summary": sorted(summary, key=lambda s: -s["runs"]), "items": items}


@router.get("/costs")
def costs(source: str = Query("live", pattern="^(demo|live|imported)$"), db: Session = Depends(get_db)):
    from collections import defaultdict

    from ..analytics import load_runs
    from ..experiments.pricing import get_budget, month_spend
    from ..models import BudgetLedger

    runs = [r for r in load_runs(db, source) if r["status"] in ("succeeded", "failed")]
    by_model: dict[str, dict] = defaultdict(lambda: {"cost": 0.0, "runs": 0, "successes": 0, "unpriced": 0, "tokens": 0})
    by_exp: dict[str, dict] = defaultdict(lambda: {"cost": 0.0, "runs": 0, "successes": 0, "experiment_id": None})
    for r in runs:
        m = by_model[r["model"]]
        e = by_exp[r["experiment"]]
        e["experiment_id"] = r["experiment_id"]
        for g in (m, e):
            g["runs"] += 1
            g["successes"] += bool(r["success"])
            g["cost"] += r["cost_usd"] or 0.0
        m["tokens"] += r["input_tokens"] + r["output_tokens"]
        m["unpriced"] += r["cost_usd"] is None
    ledger = []
    if source == "live":
        ledger = [{"id": l.id, "experiment_id": l.experiment_id, "run_id": l.run_id, "source": l.source,
                   "amount_usd": l.amount_usd, "created_at": l.created_at.isoformat()}
                  for l in db.execute(select(BudgetLedger).order_by(BudgetLedger.id.desc()).limit(100)).scalars()]
    b = get_budget(db)
    return {
        "by_model": [{"model": k, **v, "cost_per_success": v["cost"] / v["successes"] if v["successes"] else None}
                     for k, v in sorted(by_model.items(), key=lambda kv: -kv[1]["cost"])],
        "by_experiment": [{"experiment": k, **v, "cost_per_success": v["cost"] / v["successes"] if v["successes"] else None}
                          for k, v in sorted(by_exp.items(), key=lambda kv: -kv[1]["cost"])],
        "ledger": ledger,
        "budget": {**b.__dict__, "month_spend_usd": month_spend(db)},
        "note": "API costs only. Electricity, hardware and human review costs are modeled in Phase 2.",
    }
