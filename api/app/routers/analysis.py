"""Execution traces, failure analysis, AI explanations and replay."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..experiments.pricing import (
    BudgetExceeded,
    cost_of,
    current_price,
    record_spend,
    reserve_spend,
    worst_case_input_tokens,
)
from ..failures import TAXONOMY, label
from ..product_analytics import track
from ..models import (
    AgentConfiguration,
    AuditLog,
    BenchmarkTask,
    Experiment,
    ExperimentArm,
    ExperimentRun,
    ExecutionTrace,
    FailureAnalysis,
)
from ..providers import CompletionRequest, ProviderError, get_provider

router = APIRouter(prefix="/api", tags=["analysis"])

FINAL = ("succeeded", "failed", "budget_exhausted", "cancelled")


def _filtered(q, source, experiment_id, status, failure_type, model, architecture, category, search):
    q = q.where(ExperimentRun.data_source == source, Experiment.archived.is_(False))
    if experiment_id:
        q = q.where(ExperimentRun.experiment_id == experiment_id)
    if status:
        q = q.where(ExperimentRun.status == status)
    if failure_type:
        q = q.where(ExperimentRun.failure_type == failure_type)
    if model:
        q = q.where(ExperimentArm.model_id == model)
    if architecture:
        q = q.where(AgentConfiguration.architecture == architecture)
    if category:
        q = q.where(BenchmarkTask.category == category)
    if search:
        like = f"%{search.lower()}%"
        q = q.where(or_(func.lower(BenchmarkTask.task_key).like(like), func.lower(BenchmarkTask.name).like(like),
                        func.lower(ExperimentRun.error).like(like), func.lower(ExperimentRun.final_output).like(like),
                        func.lower(Experiment.name).like(like)))
    return q


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


@router.get("/traces")
def traces(
    source: str = Query("live", pattern="^(demo|live|imported)$"),
    experiment_id: int | None = None,
    status: str | None = None,
    failure_type: str | None = None,
    model: str | None = None,
    architecture: str | None = None,
    category: str | None = None,
    q: str | None = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    base = (select(ExperimentRun, ExperimentArm, BenchmarkTask, Experiment, AgentConfiguration.architecture)
            .join(ExperimentArm, ExperimentArm.id == ExperimentRun.arm_id)
            .join(BenchmarkTask, BenchmarkTask.id == ExperimentRun.task_id)
            .join(Experiment, Experiment.id == ExperimentRun.experiment_id)
            .join(AgentConfiguration, AgentConfiguration.id == ExperimentArm.agent_configuration_id)
            .where(ExperimentRun.status.in_(FINAL)))
    base = _filtered(base, source, experiment_id, status, failure_type, model, architecture, category, q)
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(base.order_by(ExperimentRun.finished_at.desc().nulls_last(), ExperimentRun.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    ids = [r[0].id for r in rows]
    steps = dict(db.execute(select(ExecutionTrace.run_id, func.count()).where(ExecutionTrace.run_id.in_(ids))
                            .group_by(ExecutionTrace.run_id)).all()) if ids else {}
    out = []
    for run, arm, task, exp, arch in rows:
        out.append({"id": run.id, "experiment_id": exp.id, "experiment": exp.name, "arm": arm.label,
                    "model": arm.model_id, "architecture": arch, "task_key": task.task_key, "task_name": task.name,
                    "category": task.category, "status": run.status, "success": run.success,
                    "failure_type": run.failure_type, "failure_label": label(run.failure_type) if run.failure_type else None,
                    "quality_score": run.quality_score, "latency_ms": run.latency_ms, "cost_usd": run.cost_usd,
                    "tokens": run.input_tokens + run.output_tokens, "retries": run.retries, "steps": steps.get(run.id, 0),
                    "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                    "data_source": run.data_source, "source_system": run.source_system,
                    "cost_basis": run.cost_basis})
    return {"total": total, "page": page, "page_size": page_size, "items": out}


@router.get("/failures/taxonomy")
def taxonomy():
    return [{"key": k, "label": v[0], "description": v[1], "corrective_action": v[2]} for k, v in TAXONOMY.items()]


@router.get("/failures")
def failures(
    source: str = Query("live", pattern="^(demo|live|imported)$"),
    experiment_id: int | None = None,
    model: str | None = None,
    architecture: str | None = None,
    db: Session = Depends(get_db),
):
    q = (select(ExperimentRun, ExperimentArm, BenchmarkTask, Experiment, AgentConfiguration.architecture,
                FailureAnalysis)
         .join(ExperimentArm, ExperimentArm.id == ExperimentRun.arm_id)
         .join(BenchmarkTask, BenchmarkTask.id == ExperimentRun.task_id)
         .join(Experiment, Experiment.id == ExperimentRun.experiment_id)
         .join(AgentConfiguration, AgentConfiguration.id == ExperimentArm.agent_configuration_id)
         .outerjoin(FailureAnalysis, FailureAnalysis.run_id == ExperimentRun.id)
         .where(ExperimentRun.status.in_(("succeeded", "failed", "budget_exhausted"))))
    q = _filtered(q, source, experiment_id, None, None, model, architecture, None, None)
    rows = db.execute(q).all()
    attempted = len(rows)
    failed = [r for r in rows if r[0].status in ("failed", "budget_exhausted")]
    by_type = Counter(r[0].failure_type or "unclassified" for r in failed)
    by_source = Counter((r[5].source if r[5] else "unclassified") for r in failed)
    by_role = Counter()
    by_stage = Counter()
    for r in failed:
        a = r[5]
        by_role[a.agent_role if a and a.agent_role else "(evaluation)"] += 1
        if a and a.stage_index is not None:
            by_stage[a.stage_index + 1] += 1

    def rate_by(idx_fn):
        g = defaultdict(lambda: [0, 0])
        for r in rows:
            k = idx_fn(r)
            g[k][1] += 1
            g[k][0] += r[0].status in ("failed", "budget_exhausted")
        return [{"key": k, "failed": f, "attempted": n, "rate": f / n if n else None}
                for k, (f, n) in sorted(g.items(), key=lambda kv: -kv[1][0])]

    matrix = defaultdict(Counter)
    for r in failed:
        matrix[r[4]][r[0].failure_type or "unclassified"] += 1
    weekly = defaultdict(Counter)
    for r in rows:
        when = r[0].finished_at or r[3].created_at
        if when:
            d = when.date()
            wk = (d - timedelta(days=d.weekday())).isoformat()
            weekly[wk]["attempted"] += 1
            weekly[wk]["failed"] += r[0].status in ("failed", "budget_exhausted")
    # SQLite returns naive datetimes; treat them as UTC so they compare with the aware fallback.
    recent = sorted(failed, key=lambda r: _aware(r[0].finished_at or datetime.min), reverse=True)[:100]
    return {
        "attempted": attempted,
        "failed": len(failed),
        "failure_rate": len(failed) / attempted if attempted else None,
        "by_type": [{"type": k, "label": label(k) if k != "unclassified" else "Unclassified", "count": v,
                     "description": TAXONOMY.get(k, ("", ""))[1]} for k, v in by_type.most_common()],
        "by_source": [{"source": k, "count": v} for k, v in by_source.most_common()],
        "by_agent": [{"agent": k, "count": v} for k, v in by_role.most_common()],
        "by_stage": [{"stage": k, "count": v} for k, v in sorted(by_stage.items())],
        "by_model": rate_by(lambda r: r[1].model_id),
        "by_architecture": rate_by(lambda r: r[4]),
        "by_category": rate_by(lambda r: r[2].category),
        "by_difficulty": rate_by(lambda r: r[2].difficulty),
        "architecture_by_type": [{"architecture": a, **dict(c)} for a, c in matrix.items()],
        "weekly": [{"week": w, "attempted": c["attempted"], "failed": c["failed"],
                    "rate": c["failed"] / c["attempted"] if c["attempted"] else None} for w, c in sorted(weekly.items())],
        "recent": [{"id": r[0].id, "experiment_id": r[3].id, "experiment": r[3].name, "task_key": r[2].task_key,
                    "task_name": r[2].name, "arm": r[1].label, "architecture": r[4], "model": r[1].model_id,
                    "failure_type": r[0].failure_type, "failure_label": label(r[0].failure_type),
                    "location": r[5].location if r[5] else None, "source": r[5].source if r[5] else None,
                    "summary": (r[5].observed[0] if r[5] and r[5].observed else r[0].error),
                    "finished_at": r[0].finished_at.isoformat() if r[0].finished_at else None} for r in recent],
        "taxonomy": taxonomy(),
    }


EXPLAIN_SYSTEM = (
    "You explain why an AI agent run failed, for an engineer. Use only the evidence given. "
    "If the evidence doesn't settle the cause, say so. Reply in at most 120 words: first the most likely cause, "
    "then one or two concrete changes to try. No preamble. Don't solve the task yourself and don't write a "
    "'FINAL ANSWER' line."
)


def _explainer(db: Session) -> tuple[str, str]:
    s = get_settings()
    if s.deepseek_api_key:
        return "deepseek", s.default_deepseek_model
    if s.anthropic_api_key:
        from ..models import Model, Provider

        m = db.execute(select(Model.model_id).join(Provider).where(Provider.key == "anthropic",
                                                                   Model.kind == "llm")).scalars().first()
        if m:
            return "anthropic", m
    return "lmstudio", s.default_local_model


@router.post("/runs/{rid}/explain")
async def explain(rid: int, db: Session = Depends(get_db)):
    """An AI-written explanation of a failure, stored apart from the rule-based analysis."""
    run = db.get(ExperimentRun, rid)
    if run is None:
        raise HTTPException(404, "Run not found")
    if run.data_source != "live":
        raise HTTPException(400, "Simulated runs have no real trace to explain.")
    a = run.analysis
    if a is None:
        raise HTTPException(400, "Only failed runs have an analysis to explain.")
    provider_key, model_id = _explainer(db)
    price = current_price(db, provider_key, model_id)
    if price is None:
        raise HTTPException(409, f"{model_id} has no price, so it can't be used until one is set in Settings.")
    steps = "\n".join(
        f"- {t.agent_role} (stage {t.stage_index + 1}): {t.status}, {t.input_tokens}+{t.output_tokens} tokens"
        + (f", error: {t.error[:300]}" if t.error else "")
        + (f"\n  output: {t.output[:600]!r}" if t.output else "") for t in run.traces)
    prompt = (f"TASK\n{run.task.description[:2000]}\n\nACCEPTANCE CRITERIA\n{run.task.acceptance_criteria[:800]}\n\n"
              f"CONFIGURATION\n{run.arm.label}\n\nAGENT STEPS\n{steps or '(none recorded)'}\n\n"
              f"FINAL OUTPUT\n{(run.final_output or '')[:1500]}\n\nCLASSIFIED AS\n{label(a.failure_type)} at {a.location}\n\n"
              "OBSERVED EVIDENCE\n" + "\n".join(f"- {o}" for o in a.observed))
    # Hold the call's worst-case cost against the monthly cap (it isn't charged to the experiment's cap).
    try:
        hold = reserve_spend(cost_of(price, worst_case_input_tokens(EXPLAIN_SYSTEM, prompt), 1500) or 0.0)
    except BudgetExceeded as e:
        raise HTTPException(409, f"{e}.") from e
    try:
        try:
            c = await get_provider(provider_key).complete(CompletionRequest(
                model=model_id, system_prompt=EXPLAIN_SYSTEM, user_prompt=prompt, temperature=0.2, max_tokens=1500,
                timeout_s=120))
        except ProviderError as e:
            raise HTTPException(502, f"{provider_key} error: {e}") from e
        cost = cost_of(price, c.input_tokens, c.output_tokens, c.cached_input_tokens)
        record_spend(db, cost, "analysis", None, run.id)
        text = c.text.strip() or "(The model returned no explanation.)"
        a.ai_explanation, a.ai_model, a.ai_cost_usd, a.ai_created_at = text, model_id, cost, datetime.now(UTC)
        db.add(AuditLog(action="run.explain", entity="experiment_run", entity_id=run.id,
                        details={"model": model_id, "cost_usd": cost}))
        track(db, "ai_explanation_requested", run_id=run.id, cost_usd=cost)
        db.commit()
    finally:
        hold.release()  # after the commit, so the recorded cost is visible to other calls first
    return {"ai_explanation": text, "ai_model": model_id, "ai_cost_usd": cost,
            "ai_created_at": a.ai_created_at.isoformat(), "local": provider_key == "lmstudio"}


class ReplayBody(BaseModel):
    agent_configuration_id: int | None = None
    provider_key: str | None = Field(None, max_length=50)
    model_id: str | None = Field(None, max_length=200)
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=16, le=8192)
    max_retries: int | None = Field(None, ge=0, le=5)
    timeout_s: float | None = Field(None, ge=5, le=3600)
    repetitions: int = Field(1, ge=1, le=10)


@router.post("/runs/{rid}/replay")
def replay(rid: int, body: ReplayBody, db: Session = Depends(get_db)):
    """Re-run one task with a changed configuration, as a new one-task draft experiment.
    It goes through the normal estimate, budget caps and confirmation when started."""
    from .experiments import ExperimentBody, create

    run = db.get(ExperimentRun, rid)
    if run is None:
        raise HTTPException(404, "Run not found")
    src = run.arm.experiment
    params = dict((src.config or {}).get("params", {}))
    for k in ("temperature", "max_tokens", "max_retries", "timeout_s"):
        if getattr(body, k) is not None:
            params[k] = getattr(body, k)
    cfg_id = body.agent_configuration_id or run.arm.agent_configuration_id
    provider = body.provider_key or run.arm.provider_key
    model_id = body.model_id or run.arm.model_id
    if provider in ("demo-hosted",):
        raise HTTPException(400, "Simulated models can't be run. Pick a real provider and model.")
    cfg = db.get(AgentConfiguration, cfg_id)
    if cfg is None:
        raise HTTPException(404, "Agent configuration not found")
    changes = []
    if cfg_id != run.arm.agent_configuration_id:
        changes.append(f"architecture {run.arm.agent_configuration.name} → {cfg.name}")
    if (provider, model_id) != (run.arm.provider_key, run.arm.model_id):
        changes.append(f"model {run.arm.model_id} → {model_id}")
    old = (src.config or {}).get("params", {})
    changes += [f"{k.replace('_', ' ')} {old.get(k)} → {params[k]}" for k in params if old.get(k) != params[k]]
    eb = ExperimentBody(
        name=f"Replay of run {rid}: {run.task.task_key}",
        description=f"Replays run {rid} from \"{src.name}\""
                    + (f" with {', '.join(changes)}." if changes else " with the same configuration."),
        hypothesis=f"The {label(run.failure_type).lower() if run.failure_type else 'result'} seen in run {rid} "
                   "changes under the modified configuration." if changes else "",
        dataset_id=run.task.dataset_id,
        arms=[{"agent_configuration_id": cfg_id, "provider_key": provider, "model_id": model_id, "is_baseline": True}],
        task_ids=[run.task_id], repetitions=body.repetitions, concurrency=1,
        max_time_s=int((src.config or {}).get("max_time_s", 1800)), randomize=False,
        use_judge=bool((src.config or {}).get("judge")), params=params,
    )
    exp = create(eb, db)
    e = db.get(Experiment, exp["id"])
    e.config = {**e.config, "replay_of_run": rid, "replay_changes": changes}
    track(db, "replay_started", run_id=rid, experiment_id=e.id)
    db.commit()
    exp["config"] = e.config
    return exp


@router.post("/runs/{rid}/regrade")
async def regrade(rid: int, db: Session = Depends(get_db)):
    """Grade a run's stored final answer again, without re-running the agents: for runs whose
    grading broke, or after a grader fix. A judge call is paid and counted in the budget."""
    from ..agents.routing import participating_models
    from ..agents.routing import resolve as resolve_route
    from ..evaluation.engine import grade
    from ..experiments.executor import reserve_judge_call, store_grading
    from ..experiments.pricing import BudgetExceeded
    from ..failures import record_analysis
    from ..models import EvaluationResult

    run = db.get(ExperimentRun, rid)
    if run is None:
        raise HTTPException(404, "Run not found")
    if run.data_source != "live":
        raise HTTPException(400, "Simulated runs can't be graded again.")
    if run.status not in ("succeeded", "failed") or not run.evaluations:
        raise HTTPException(409, "Only runs that reached grading can be graded again.")
    exp = run.arm.experiment
    j = (exp.config or {}).get("judge")
    # The models that actually wrote this answer: a routed arm's route and any per-role overrides.
    spec, _, model_id, _ = resolve_route((run.arm.config_snapshot or {}).get("spec") or {}, run.arm.provider_key,
                                         run.arm.model_id, run.task)
    tested = participating_models(spec, (run.extra or {}).get("routed_model") or model_id)
    hold = None
    if run.task.eval_method == "judge" and j:
        # The same rules as during the experiment: a priced judge, held against every cap.
        try:
            hold = reserve_judge_call(db, j, run.task, run.final_output or "", exp.id,
                                      (exp.config or {}).get("max_cost_usd"))
        except BudgetExceeded as e:
            raise HTTPException(409, str(e)) from e
    try:
        jcfg = {"provider": get_provider(j["provider_key"]), **j} if j else None
        g = await grade(run.task, run.final_output or "", tested, jcfg)
        db.query(EvaluationResult).filter(EvaluationResult.run_id == run.id).delete()
        store_grading(db, run, g, (j or {}).get("provider_key"), exp.id)
        db.flush()
        record_analysis(db, run)
        db.add(AuditLog(action="run.regrade", entity="experiment_run", entity_id=run.id,
                        details={"status": run.status, "confidence": run.grading_confidence}))
        db.commit()
    finally:
        if hold is not None:
            hold.release()
    return {"status": run.status, "success": run.success, "grading_confidence": run.grading_confidence,
            "failure_type": run.failure_type}
