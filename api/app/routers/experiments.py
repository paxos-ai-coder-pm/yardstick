from __future__ import annotations

import asyncio
import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..agents.routing import participating_models
from ..analytics import comparison
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..experiments import events
from ..experiments.estimate import arm_dicts, estimate
from ..experiments.executor import queue_experiment, selected_tasks
from ..experiments.pricing import experiment_spend
from ..product_analytics import track
from ..models import (
    AgentConfiguration,
    AuditLog,
    BenchmarkTask,
    Dataset,
    Experiment,
    ExperimentArm,
    ExperimentRun,
    Model,
    Provider,
)

router = APIRouter(prefix="/api", tags=["experiments"])


class ArmBody(BaseModel):
    agent_configuration_id: int
    provider_key: str
    model_id: str = Field(min_length=1, max_length=200)
    is_baseline: bool = False


class Params(BaseModel):
    temperature: float = Field(0.2, ge=0, le=2)
    max_tokens: int = Field(512, ge=16, le=8192)
    top_p: float | None = Field(None, gt=0, le=1)
    timeout_s: float = Field(300, ge=5, le=3600)
    max_retries: int = Field(2, ge=0, le=5)


class Constraints(BaseModel):
    min_success_rate: float | None = Field(None, ge=0, le=1)
    min_quality: float | None = Field(None, ge=0, le=1)
    max_cost_per_success_usd: float | None = Field(None, ge=0)
    max_p95_latency_s: float | None = Field(None, ge=0)


class ExperimentBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    hypothesis: str = ""
    dataset_id: int
    arms: list[ArmBody] = Field(min_length=1, max_length=8)
    task_ids: list[int] | None = None
    split: str = Field("dev", pattern="^(dev|holdout)$")
    repetitions: int = Field(3, ge=1, le=20)
    concurrency: int = Field(1, ge=1, le=16)
    max_cost_usd: float | None = Field(None, ge=0)
    quality_threshold: float = Field(0.6, ge=0, le=1)
    max_time_s: int = Field(1800, ge=30, le=14_400)
    randomize: bool = True
    use_judge: bool = True
    judge_model: str | None = None
    params: Params = Params()
    constraints: Constraints = Constraints()
    metrics: list[str] = ["success_rate", "quality", "cost_per_success", "latency", "tokens", "failure_rate",
                          "retry_rate"]


def pick_judge(db: Session, body: ExperimentBody, tested: set[str]) -> dict | None:
    s = get_settings()
    if s.deepseek_api_key:
        judge = body.judge_model or s.default_deepseek_judge
        if judge in tested:  # never let a model grade itself when another is available
            judge = next((m for m in (s.default_deepseek_judge, s.default_deepseek_model) if m not in tested), judge)
        return {"provider_key": "deepseek", "model_id": judge}
    if s.anthropic_api_key:
        if body.judge_model:
            return {"provider_key": "anthropic", "model_id": body.judge_model}
        candidates = [m for (m,) in db.execute(select(Model.model_id).join(Provider).where(
            Provider.key == "anthropic", Model.kind == "llm"))]
        other = [m for m in candidates if m not in tested]
        if other:
            return {"provider_key": "anthropic", "model_id": other[0]}
        return None
    return {"provider_key": "lmstudio", "model_id": body.judge_model or s.default_local_judge}


def _resolve(db: Session, body: ExperimentBody):
    if db.get(Dataset, body.dataset_id) is None:
        raise HTTPException(404, "Dataset not found")
    arms = []
    for a in body.arms:
        cfg = db.get(AgentConfiguration, a.agent_configuration_id)
        if cfg is None:
            raise HTTPException(404, f"Agent configuration {a.agent_configuration_id} not found")
        if a.provider_key in ("mock",):
            raise HTTPException(400, "The mock provider is for tests only")
        arms.append((a, cfg))
    if sum(a.is_baseline for a in body.arms) > 1:
        raise HTTPException(400, "Only one arm can be the baseline")
    if body.task_ids is not None:
        # A list means exactly these tasks; omit task_ids (null) to run the whole split.
        if not body.task_ids:
            raise HTTPException(400, "Select at least one task, or run the whole split.")
    stub = Experiment(dataset_id=body.dataset_id, config={"task_ids": body.task_ids, "split": body.split})
    tasks = selected_tasks(db, stub)
    if body.task_ids is not None:
        unknown = sorted(set(body.task_ids) - {t.id for t in tasks})
        if unknown:
            raise HTTPException(400, f"Tasks not in this dataset: {', '.join(map(str, unknown[:20]))}")
    if not tasks:
        raise HTTPException(400, "No tasks match the selection")
    judge = None
    has_judge_tasks = any(t.eval_method == "judge" for t in tasks)
    if has_judge_tasks:
        if body.use_judge:
            # Every model that writes part of an answer, including per-role overrides and routes.
            tested = set().union(*(participating_models(c.spec, a.model_id) for a, c in arms))
            judge = pick_judge(db, body, tested)
        if judge is None:
            tasks = [t for t in tasks if t.eval_method != "judge"]
            if not tasks:
                raise HTTPException(400, "Every selected task needs a judge, and no judge is available")
    return arms, tasks, judge


def _estimate(db: Session, body: ExperimentBody, arms, tasks, judge, spent: float = 0.0) -> dict:
    est = estimate(db, [{"provider_key": a.provider_key, "model_id": a.model_id, "spec": cfg.spec,
                         "label": f"{cfg.name} · {a.model_id}"} for a, cfg in arms],
                   tasks, body.repetitions, body.params.max_tokens, body.concurrency, judge, spent)
    if body.max_cost_usd is not None and est["cost_usd"] > body.max_cost_usd and est["decision"] != "blocked":
        est["decision"] = "blocked"
        est["reasons"].append(f"Estimated ${est['cost_usd']:.2f} is over this experiment's ${body.max_cost_usd:.2f} limit.")
    est["tasks"] = len(tasks)
    est["runs"] = len(tasks) * body.repetitions * len(arms)
    est["judge"] = judge
    est["judge_confidence"] = None if not judge else (
        "local judge, low confidence" if judge["provider_key"] in ("lmstudio", "custom") else "independent")
    return est


@router.post("/experiments/estimate")
def estimate_route(body: ExperimentBody, db: Session = Depends(get_db)):
    arms, tasks, judge = _resolve(db, body)
    return _estimate(db, body, arms, tasks, judge)


def exp_dict(e: Experiment, spent: float | None = None) -> dict:
    counts: dict[str, int] = {}
    return {"id": e.id, "name": e.name, "description": e.description, "hypothesis": e.hypothesis,
            "dataset_id": e.dataset_id, "dataset": e.dataset.name if e.dataset else None, "config": e.config,
            "status": e.status, "status_note": e.status_note, "data_source": e.data_source, "estimate": e.estimate,
            "archived": e.archived, "created_at": e.created_at.isoformat(), "source_system": e.source_system,
            "started_at": e.started_at.isoformat() if e.started_at else None,
            "finished_at": e.finished_at.isoformat() if e.finished_at else None, "spent_usd": spent,
            "arms": [{"id": a.id, "label": a.label, "provider_key": a.provider_key, "model_id": a.model_id,
                      "is_baseline": a.is_baseline, "agent_configuration_id": a.agent_configuration_id,
                      "architecture": a.agent_configuration.architecture,
                      "spec": a.config_snapshot.get("spec")} for a in e.arms], **counts}


@router.post("/experiments")
def create(body: ExperimentBody, db: Session = Depends(get_db)):
    arms, tasks, judge = _resolve(db, body)
    est = _estimate(db, body, arms, tasks, judge)
    cfg = body.model_dump(exclude={"name", "description", "hypothesis", "dataset_id", "arms", "use_judge",
                                   "judge_model"})
    cfg["task_ids"] = [t.id for t in tasks]
    cfg["judge"] = judge
    exp = Experiment(name=body.name, description=body.description, hypothesis=body.hypothesis,
                     dataset_id=body.dataset_id, config=cfg, status="draft", data_source="live", estimate=est,
                     judge_model=judge["model_id"] if judge else None)
    db.add(exp)
    db.flush()
    has_baseline = any(a.is_baseline for a, _ in arms)
    for i, (a, c) in enumerate(arms):
        db.add(ExperimentArm(experiment_id=exp.id, agent_configuration_id=c.id, provider_key=a.provider_key,
                             model_id=a.model_id, label=f"{c.name} · {a.model_id}",
                             is_baseline=a.is_baseline or (not has_baseline and i == 0),
                             config_snapshot={"spec": c.spec, "version": c.version, "name": c.name}))
    db.add(AuditLog(action="experiment.create", entity="experiment", entity_id=exp.id, details={"arms": len(arms)}))
    track(db, "experiment_created", experiment_id=exp.id, arms=len(arms), tasks=len(tasks))
    db.commit()
    db.refresh(exp)
    return exp_dict(exp)


@router.get("/experiments")
def list_experiments(source: str = "live", archived: bool = False, db: Session = Depends(get_db)):
    rows = db.execute(select(Experiment).where(Experiment.data_source == source, Experiment.archived.is_(archived))
                      .order_by(Experiment.created_at.desc())).scalars()
    out = []
    for e in rows:
        d = exp_dict(e)
        statuses = db.execute(select(ExperimentRun.status).where(ExperimentRun.experiment_id == e.id)).scalars().all()
        d["run_counts"] = {s: statuses.count(s) for s in set(statuses)}
        d["total_runs"] = len(statuses)
        out.append(d)
    return out


def _get(db: Session, eid: int) -> Experiment:
    e = db.get(Experiment, eid)
    if e is None:
        raise HTTPException(404, "Experiment not found")
    return e


@router.get("/experiments/{eid}")
def get_experiment(eid: int, db: Session = Depends(get_db)):
    e = _get(db, eid)
    d = exp_dict(e, experiment_spend(db, e.id))
    statuses = db.execute(select(ExperimentRun.status).where(ExperimentRun.experiment_id == e.id)).scalars().all()
    d["run_counts"] = {s: statuses.count(s) for s in set(statuses)}
    d["total_runs"] = len(statuses) or (e.estimate or {}).get("runs", 0)
    return d


class StartBody(BaseModel):
    confirm: bool = False


@router.post("/experiments/{eid}/start")
def start(eid: int, body: StartBody = StartBody(), db: Session = Depends(get_db)):
    e = _get(db, eid)
    if e.data_source != "live":
        raise HTTPException(400, "Imported experiments record runs from another tool and can't be run here."
                            if e.data_source == "imported" else
                            "Demo experiments are simulated and can't be run. Duplicate it to run it live.")
    if e.status not in ("draft",):
        raise HTTPException(409, f"Experiment is {e.status}; only a draft can be started")
    tasks = selected_tasks(db, e)
    judge = e.config.get("judge")
    est = estimate(db, arm_dicts(e.arms), tasks, int(e.config.get("repetitions", 1)),
                   int(e.config.get("params", {}).get("max_tokens", 512)), int(e.config.get("concurrency", 1)), judge)
    cap = e.config.get("max_cost_usd")
    if cap is not None and est["cost_usd"] > cap:
        est["decision"] = "blocked"
        est["reasons"].append(f"Estimated ${est['cost_usd']:.2f} is over this experiment's ${cap:.2f} limit.")
    e.estimate = {**(e.estimate or {}), **est}
    if est["decision"] == "blocked":
        db.commit()
        raise HTTPException(409, {"message": "Blocked by the budget rules", "reasons": est["reasons"], "estimate": est})
    if est["decision"] == "confirm" and not body.confirm:
        db.commit()
        raise HTTPException(409, {"message": f"Estimated cost ${est['cost_usd']:.2f} needs your confirmation",
                                  "needs_confirmation": True, "estimate": est})
    if est["decision"] == "confirm":
        e.confirmed_cost_usd = est["cost_usd"]
    # Claim the draft atomically, so two Start clicks at once can't queue it twice.
    db.flush()
    claimed = db.execute(update(Experiment).where(Experiment.id == eid, Experiment.status == "draft")
                         .values(status="queued").execution_options(synchronize_session=False)).rowcount
    if not claimed:
        db.rollback()
        raise HTTPException(409, "Experiment was already started")
    queue_experiment(db, e)
    track(db, "experiment_started", experiment_id=e.id, estimated_cost_usd=est["cost_usd"])
    db.commit()
    return get_experiment(eid, db)


@router.post("/experiments/{eid}/pause")
def pause(eid: int, db: Session = Depends(get_db)):
    e = _get(db, eid)
    if e.status not in ("running", "queued"):
        raise HTTPException(409, f"Experiment is {e.status}")
    e.status = "paused"
    db.add(AuditLog(action="experiment.pause", entity="experiment", entity_id=e.id))
    db.commit()
    events.publish(e.id, {"type": "experiment_status", "status": "paused"})
    return get_experiment(eid, db)


@router.post("/experiments/{eid}/resume")
def resume(eid: int, db: Session = Depends(get_db)):
    e = _get(db, eid)
    if e.status != "paused":
        raise HTTPException(409, f"Experiment is {e.status}")
    queue_experiment(db, e)
    db.commit()
    return get_experiment(eid, db)


@router.post("/experiments/{eid}/cancel")
def cancel(eid: int, db: Session = Depends(get_db)):
    e = _get(db, eid)
    if e.status in ("completed", "cancelled", "budget_exhausted"):
        raise HTTPException(409, f"Experiment is already {e.status}")
    was = e.status
    e.status = "cancelled"
    if was in ("draft", "paused", "queued"):
        from datetime import UTC, datetime

        e.finished_at = datetime.now(UTC)
        db.query(ExperimentRun).filter(ExperimentRun.experiment_id == e.id,
                                       ExperimentRun.status == "pending").update({"status": "cancelled"})
    db.add(AuditLog(action="experiment.cancel", entity="experiment", entity_id=e.id))
    if was in ("draft", "paused", "queued"):
        # No executor pass will finish it, so settle any recommendation it was validating here.
        from .optimize import finalize_validations

        finalize_validations(db, e.id)
    db.commit()
    events.publish(e.id, {"type": "experiment_status", "status": "cancelled"})
    return get_experiment(eid, db)


@router.post("/experiments/{eid}/duplicate")
def duplicate(eid: int, db: Session = Depends(get_db)):
    src = _get(db, eid)
    if src.data_source == "imported":
        raise HTTPException(400, "Imported experiments record runs from another tool; there is nothing to re-run here.")
    cfg = {k: v for k, v in src.config.items() if k != "seed"}
    exp = Experiment(name=f"{src.name} (copy)", description=src.description, hypothesis=src.hypothesis,
                     dataset_id=src.dataset_id, config=cfg, status="draft", data_source="live",
                     estimate=None, judge_model=src.judge_model)
    db.add(exp)
    db.flush()
    for a in src.arms:
        db.add(ExperimentArm(experiment_id=exp.id, agent_configuration_id=a.agent_configuration_id,
                             provider_key=a.provider_key, model_id=a.model_id, label=a.label,
                             is_baseline=a.is_baseline, config_snapshot=a.config_snapshot))
    db.commit()
    db.refresh(exp)
    return exp_dict(exp)


@router.post("/experiments/{eid}/archive")
def archive(eid: int, db: Session = Depends(get_db)):
    e = _get(db, eid)
    if e.status in ("running", "queued"):
        raise HTTPException(409, "Pause or cancel the experiment first")
    e.archived = not e.archived
    db.commit()
    return {"archived": e.archived}


def run_dict(r: ExperimentRun, full: bool = False) -> dict:
    d = {"id": r.id, "arm_id": r.arm_id, "arm": r.arm.label, "task_id": r.task_id, "task_key": r.task.task_key,
         "task_name": r.task.name, "category": r.task.category, "difficulty": r.task.difficulty,
         "repetition": r.repetition, "order_index": r.order_index, "status": r.status, "success": r.success,
         "quality_score": r.quality_score, "grading_confidence": r.grading_confidence, "latency_ms": r.latency_ms,
         "input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "cost_usd": r.cost_usd,
         "cost_verified": r.cost_verified, "retries": r.retries, "failure_type": r.failure_type, "error": r.error,
         "data_source": r.data_source, "source_system": r.source_system, "cost_basis": r.cost_basis,
         "reported_cost_usd": r.reported_cost_usd, "extra": r.extra or {}}
    if full:
        from ..failures import TAXONOMY

        exp = r.arm.experiment
        d["experiment"] = {"id": exp.id, "name": exp.name, "status": exp.status,
                           "replay_of_run": (exp.config or {}).get("replay_of_run")}
        d["provider"], d["model"] = r.arm.provider_key, r.arm.model_id
        d["architecture"] = r.arm.agent_configuration.architecture
        d["agent_configuration_id"] = r.arm.agent_configuration_id
        d["spec"] = (r.arm.config_snapshot or {}).get("spec")
        d["params"] = (exp.config or {}).get("params", {})
        d["started_at"] = r.started_at.isoformat() if r.started_at else None
        d["finished_at"] = r.finished_at.isoformat() if r.finished_at else None
        d["final_output"] = r.final_output
        d["task"] = {"description": r.task.description, "acceptance_criteria": r.task.acceptance_criteria,
                     "eval_method": r.task.eval_method, "reference_answer": r.task.reference_answer,
                     "expected_outcome": r.task.expected_outcome}
        d["traces"] = [{"agent_role": t.agent_role, "stage_index": t.stage_index, "step_index": t.step_index,
                        "status": t.status, "model": t.model,
                        "depends_on": t.depends_on, "input_messages": t.input_messages, "output": t.output,
                        "input_tokens": t.input_tokens, "output_tokens": t.output_tokens, "cost_usd": t.cost_usd,
                        "cached_input_tokens": t.cached_input_tokens, "reasoning_tokens": t.reasoning_tokens,
                        "latency_ms": t.latency_ms, "attempts": t.attempts, "error": t.error,
                        "failure_type": t.failure_type, "attempt_log": t.attempt_log or [],
                        "started_offset_ms": t.started_offset_ms, "finished_offset_ms": t.finished_offset_ms}
                       for t in r.traces]
        a = r.analysis
        d["analysis"] = None if a is None else {
            "failure_type": a.failure_type, "label": TAXONOMY.get(a.failure_type, (a.failure_type,))[0],
            "source": a.source, "agent_role": a.agent_role, "stage_index": a.stage_index, "location": a.location,
            "observed": a.observed, "probable_cause": a.probable_cause, "corrective_action": a.corrective_action,
            "classifier_version": a.classifier_version, "ai_explanation": a.ai_explanation, "ai_model": a.ai_model,
            "ai_cost_usd": a.ai_cost_usd, "ai_created_at": a.ai_created_at.isoformat() if a.ai_created_at else None}
        d["evaluations"] = [{"method": v.method, "dimension": v.dimension, "score": v.score, "passed": v.passed,
                             "confidence": v.confidence, "evaluator_model": v.evaluator_model, "details": v.details}
                            for v in r.evaluations]
    return d


@router.get("/experiments/{eid}/runs")
def runs(eid: int, db: Session = Depends(get_db)):
    _get(db, eid)
    rows = db.execute(select(ExperimentRun).where(ExperimentRun.experiment_id == eid)
                      .order_by(ExperimentRun.order_index)).scalars()
    return [run_dict(r) for r in rows]


@router.get("/runs/{rid}")
def run_detail(rid: int, db: Session = Depends(get_db)):
    r = db.get(ExperimentRun, rid)
    if r is None:
        raise HTTPException(404, "Run not found")
    return run_dict(r, full=True)


@router.get("/experiments/{eid}/comparison")
def compare(eid: int, db: Session = Depends(get_db)):
    return comparison(db, _get(db, eid))


@router.get("/experiments/{eid}/export")
def export(eid: int, format: str = "json", db: Session = Depends(get_db)):
    e = _get(db, eid)
    rs = runs(eid, db)
    if format == "csv":
        buf = io.StringIO()
        cols = list(rs[0].keys()) if rs else ["id"]
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        w.writerows(rs)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=experiment-{eid}.csv"})
    payload = {"experiment": get_experiment(eid, db), "comparison": comparison(db, e), "runs": rs}
    return Response(json.dumps(payload, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": f"attachment; filename=experiment-{eid}.json"})


@router.websocket("/experiments/{eid}/ws")
async def ws(websocket: WebSocket, eid: int):
    await websocket.accept()
    q = events.subscribe(eid)
    try:
        db = SessionLocal()
        try:
            e = db.get(Experiment, eid)
            status = e.status if e else "unknown"
        finally:
            db.close()
        await websocket.send_json({"type": "snapshot", "status": status, **events.snapshot(eid)})
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=15)
                await websocket.send_json(ev)
            except TimeoutError:
                await websocket.send_json({"type": "ping"})
    except WebSocketDisconnect:
        pass
    finally:
        events.unsubscribe(eid, q)
