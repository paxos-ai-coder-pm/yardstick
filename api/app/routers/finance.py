"""ROI calculator, financial simulator and executive reports."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import finance
from ..db import get_db
from ..product_analytics import track
from ..models import AuditLog, Experiment, ExperimentRun, FinancialScenario, Report
from ..reports.builder import build
from ..reports.export import EXPORTERS

router = APIRouter(prefix="/api", tags=["finance"])


def _exp(db: Session, eid: int) -> Experiment:
    e = db.get(Experiment, eid)
    if e is None:
        raise HTTPException(404, "Experiment not found")
    return e


@router.get("/finance/assumptions")
def assumptions():
    return {"assumptions": finance.assumption_list(finance.defaults()), "scale_points": finance.SCALE_POINTS,
            "scenario_rules": finance.SCENARIO_RULES}


@router.get("/finance/experiments")
def experiments_with_results(source: str = Query("live", pattern="^(demo|live|imported)$"), db: Session = Depends(get_db)):
    """Experiments that have graded runs, with their arms, for the calculator's pickers."""
    out = []
    for e in db.execute(select(Experiment).where(Experiment.data_source == source, Experiment.archived.is_(False))
                        .order_by(Experiment.created_at.desc())).scalars():
        graded = db.execute(select(ExperimentRun.arm_id).where(
            ExperimentRun.experiment_id == e.id, ExperimentRun.status.in_(("succeeded", "failed")))).scalars().all()
        if not graded:
            continue
        out.append({"id": e.id, "name": e.name, "status": e.status, "runs": len(graded),
                    "arms": [{"id": a.id, "label": a.label, "is_baseline": a.is_baseline,
                              "runs": graded.count(a.id)} for a in e.arms]})
    return out


class ModelBody(BaseModel):
    experiment_id: int
    candidate_arm_id: int
    baseline_arm_id: int | None = None  # None = compare with the manual process
    assumptions: dict = Field(default_factory=dict)


@router.post("/finance/model")
def run_model(body: ModelBody, db: Session = Depends(get_db)):
    e = _exp(db, body.experiment_id)
    try:
        return finance.model(db, e, body.candidate_arm_id, body.baseline_arm_id, _clean(body.assumptions))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


def _clean(values: dict) -> dict:
    out = {}
    for k, v in values.items():
        if k not in finance.ASSUMPTIONS:
            continue
        if v is None or v == "":
            out[k] = None if finance.ASSUMPTIONS[k][1] is None else finance.ASSUMPTIONS[k][1]
            continue
        try:
            f = float(v)
        except (TypeError, ValueError) as err:
            raise HTTPException(422, f"{finance.ASSUMPTIONS[k][0]} must be a number") from err
        lo, hi = finance.ASSUMPTIONS[k][4], finance.ASSUMPTIONS[k][5]
        if not lo <= f <= hi:
            raise HTTPException(422, f"{finance.ASSUMPTIONS[k][0]} must be between {lo:g} and {hi:g}")
        out[k] = f
    return out


class ScenarioBody(ModelBody):
    name: str = Field(min_length=1, max_length=200)


@router.get("/finance/scenarios")
def scenarios(db: Session = Depends(get_db)):
    rows = db.execute(select(FinancialScenario).order_by(FinancialScenario.created_at.desc())).scalars()
    return [{"id": s.id, "name": s.name, "experiment_id": s.experiment_id, "baseline_arm_id": s.baseline_arm_id,
             "candidate_arm_id": s.candidate_arm_id, "assumptions": s.assumptions,
             "created_at": s.created_at.isoformat()} for s in rows]


def _check_arms(e: Experiment, candidate_arm_id: int, baseline_arm_id: int | None) -> None:
    ids = {a.id for a in e.arms}
    if candidate_arm_id not in ids:
        raise HTTPException(400, "The candidate configuration is not part of this experiment")
    if baseline_arm_id is not None and baseline_arm_id not in ids:
        raise HTTPException(400, "The baseline configuration is not part of this experiment")
    if baseline_arm_id == candidate_arm_id:
        raise HTTPException(400, "The candidate and the baseline are the same configuration")


@router.post("/finance/scenarios")
def save_scenario(body: ScenarioBody, db: Session = Depends(get_db)):
    _check_arms(_exp(db, body.experiment_id), body.candidate_arm_id, body.baseline_arm_id)
    s = FinancialScenario(name=body.name, experiment_id=body.experiment_id, baseline_arm_id=body.baseline_arm_id,
                          candidate_arm_id=body.candidate_arm_id, assumptions=_clean(body.assumptions))
    db.add(s)
    db.commit()
    return {"id": s.id, "name": s.name}


@router.delete("/finance/scenarios/{sid}")
def delete_scenario(sid: int, db: Session = Depends(get_db)):
    s = db.get(FinancialScenario, sid)
    if s is None:
        raise HTTPException(404, "Scenario not found")
    db.execute(Report.__table__.update().where(Report.scenario_id == sid).values(scenario_id=None))
    db.delete(s)
    db.commit()
    return {"deleted": sid}


class ReportBody(BaseModel):
    experiment_id: int
    title: str | None = Field(None, max_length=300)
    business_problem: str | None = Field(None, max_length=4000)
    candidate_arm_id: int | None = None
    baseline: str = Field("arm", pattern="^(arm|manual)$")
    baseline_arm_id: int | None = None  # a specific baseline arm; None = the experiment's baseline
    scenario_id: int | None = None
    assumptions: dict = Field(default_factory=dict)


def _inputs(db: Session, body: ReportBody) -> dict:
    inputs = body.model_dump()
    if body.scenario_id:
        s = db.get(FinancialScenario, body.scenario_id)
        if s is None:
            raise HTTPException(404, "Scenario not found")
        if s.experiment_id != body.experiment_id:
            raise HTTPException(400, "That scenario belongs to a different experiment")
        inputs["assumptions"] = s.assumptions
        # The scenario's exact arms, so the report compares what the scenario compared.
        inputs["candidate_arm_id"] = s.candidate_arm_id
        inputs["baseline"] = "manual" if s.baseline_arm_id is None else "arm"
        inputs["baseline_arm_id"] = s.baseline_arm_id
    else:
        inputs["assumptions"] = _clean(body.assumptions)
    return inputs


def _build(db: Session, e: Experiment, inputs: dict) -> dict:
    try:
        return build(db, e, inputs)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


@router.post("/reports/preview")
def preview(body: ReportBody, db: Session = Depends(get_db)):
    return _build(db, _exp(db, body.experiment_id), _inputs(db, body))


@router.post("/reports")
def create_report(body: ReportBody, db: Session = Depends(get_db)):
    e = _exp(db, body.experiment_id)
    inputs = _inputs(db, body)
    content = _build(db, e, inputs)
    r = Report(title=content["title"], experiment_id=e.id, scenario_id=body.scenario_id, inputs=inputs,
               content=content, data_source=e.data_source)
    db.add(r)
    db.flush()
    db.add(AuditLog(action="report.create", entity="report", entity_id=r.id, details={"experiment_id": e.id}))
    db.commit()
    return _report_dict(r, full=True)


def _report_dict(r: Report, full: bool = False) -> dict:
    d = {"id": r.id, "title": r.title, "experiment_id": r.experiment_id, "data_source": r.data_source,
         "created_at": r.created_at.isoformat()}
    if full:
        d["content"] = r.content
        d["inputs"] = r.inputs
    return d


@router.get("/reports")
def list_reports(db: Session = Depends(get_db)):
    return [_report_dict(r) for r in db.execute(select(Report).order_by(Report.created_at.desc())).scalars()]


@router.get("/reports/{rid}")
def get_report(rid: int, db: Session = Depends(get_db)):
    r = db.get(Report, rid)
    if r is None:
        raise HTTPException(404, "Report not found")
    return _report_dict(r, full=True)


@router.delete("/reports/{rid}")
def delete_report(rid: int, db: Session = Depends(get_db)):
    r = db.get(Report, rid)
    if r is None:
        raise HTTPException(404, "Report not found")
    db.delete(r)
    db.commit()
    return {"deleted": rid}


@router.get("/reports/{rid}/export")
def export_report(rid: int, format: str = Query("pdf", pattern="^(pdf|xlsx|csv|json)$"), db: Session = Depends(get_db)):
    r = db.get(Report, rid)
    if r is None:
        raise HTTPException(404, "Report not found")
    fn, media = EXPORTERS[format]
    slug = re.sub(r"[^a-z0-9]+", "-", r.title.lower()).strip("-")[:60] or "report"
    db.add(AuditLog(action="report.export", entity="report", entity_id=r.id, details={"format": format}))
    track(db, "report_exported", report_id=r.id, format=format)
    db.commit()
    return Response(fn(r.content), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="yardstick-{r.id}-{slug}.{format}"'})


@router.get("/summary")
def summary(experiment_id: int | None = None, source: str = Query("live", pattern="^(demo|live|imported)$"),
            db: Session = Depends(get_db)):
    """The executive summary of one experiment (default: the most recent with graded runs)."""
    if experiment_id is None:
        experiment_id = db.execute(
            select(Experiment.id).join(ExperimentRun, ExperimentRun.experiment_id == Experiment.id)
            .where(Experiment.data_source == source, Experiment.archived.is_(False),
                   ExperimentRun.status.in_(("succeeded", "failed")))
            .order_by(Experiment.created_at.desc()).limit(1)).scalar_one_or_none()
        if experiment_id is None:
            return {"empty": True}
    e = _exp(db, experiment_id)
    if e.data_source != source:
        # An experiment from another source must not show under this source's label.
        raise HTTPException(400, f"Experiment {experiment_id} is {e.data_source} data, not {source}")
    content = build(db, e, {})
    keep = {"executive_summary", "recommendations", "annual_savings", "risks", "statistics"}
    content["sections"] = [s for s in content["sections"] if s["key"] in keep]
    return content
