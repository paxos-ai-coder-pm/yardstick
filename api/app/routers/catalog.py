from __future__ import annotations

import csv
import io
import json
import math

import jsonschema

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents.architectures import stages_from_graph, validate_spec
from ..db import get_db
from ..evaluation.graders import MAX_SQL_SETUP_CHARS
from ..product_analytics import track
from ..models import AgentConfiguration, AuditLog, BenchmarkTask, Dataset

router = APIRouter(prefix="/api", tags=["catalog"])

CATEGORIES = ["software_development", "bug_fixing", "data_analysis", "mathematical_reasoning", "logical_reasoning",
              "document_summarization", "information_extraction", "sql_generation", "product_management",
              "business_decision", "log_analysis", "financial_analysis"]
DIFFICULTIES = ["beginner", "intermediate", "advanced", "expert"]
METHODS = ["exact_match", "numeric", "json_schema", "contains_all", "sql_result", "unit_tests", "judge"]
MAX_UPLOAD_BYTES = 2_000_000
MAX_UPLOAD_TASKS = 5000


def task_dict(t: BenchmarkTask, full: bool = False) -> dict:
    d = {"id": t.id, "task_key": t.task_key, "name": t.name, "category": t.category, "difficulty": t.difficulty,
         "eval_method": t.eval_method, "split": t.split, "deterministic": t.deterministic,
         "description": t.description if full else t.description[:240]}
    if full:
        d.update({"input_data": t.input_data, "reference_answer": t.reference_answer,
                  "expected_outcome": t.expected_outcome, "acceptance_criteria": t.acceptance_criteria,
                  "eval_config": t.eval_config, "max_time_s": t.max_time_s, "max_cost_usd": t.max_cost_usd})
    return d


@router.get("/datasets")
def datasets(db: Session = Depends(get_db)):
    # Imported work items (LoLo, 9to5) are not benchmarks and can't be run.
    rows = db.execute(select(Dataset, func.count(BenchmarkTask.id)).outerjoin(BenchmarkTask)
                      .where(Dataset.source != "import").group_by(Dataset.id).order_by(Dataset.id)).all()
    out = []
    for d, n in rows:
        det = db.execute(select(func.count()).where(BenchmarkTask.dataset_id == d.id,
                                                    BenchmarkTask.eval_method != "judge")).scalar_one()
        hold = db.execute(select(func.count()).where(BenchmarkTask.dataset_id == d.id,
                                                     BenchmarkTask.split == "holdout")).scalar_one()
        out.append({"id": d.id, "name": d.name, "version": d.version, "description": d.description,
                    "source": d.source, "tasks": n, "deterministic": det, "holdout": hold})
    return out


@router.get("/datasets/{dataset_id}/tasks")
def dataset_tasks(dataset_id: int, db: Session = Depends(get_db)):
    if db.get(Dataset, dataset_id) is None:
        raise HTTPException(404, "Dataset not found")
    return [task_dict(t) for t in db.execute(select(BenchmarkTask).where(
        BenchmarkTask.dataset_id == dataset_id).order_by(BenchmarkTask.task_key)).scalars()]


@router.get("/tasks/{task_id}")
def task(task_id: int, db: Session = Depends(get_db)):
    t = db.get(BenchmarkTask, task_id)
    if t is None:
        raise HTTPException(404, "Task not found")
    return task_dict(t, full=True)


def _validate_row(i: int, row: dict) -> tuple[dict | None, str | None]:
    req = ["task_key", "name", "description", "category", "difficulty", "eval_method"]
    missing = [k for k in req if not str(row.get(k) or "").strip()]
    if missing:
        return None, f"Row {i}: missing {', '.join(missing)}"
    if row["difficulty"] not in DIFFICULTIES:
        return None, f"Row {i}: difficulty must be one of {', '.join(DIFFICULTIES)}"
    if row["eval_method"] not in METHODS:
        return None, f"Row {i}: eval_method must be one of {', '.join(METHODS)}"
    cfg = row.get("eval_config") or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg) if cfg.strip() else {}
        except json.JSONDecodeError:
            return None, f"Row {i}: eval_config is not valid JSON"
    if not isinstance(cfg, dict):
        return None, f"Row {i}: eval_config must be a JSON object"
    problem = _config_problem(row["eval_method"], cfg)
    if problem:
        return None, f"Row {i}: eval_config for {row['eval_method']}: {problem}"
    split = row.get("split") or "dev"
    if split not in ("dev", "holdout"):
        return None, f"Row {i}: split must be dev or holdout"
    max_time = _number(row.get("max_time_s"), 900, int)
    if max_time is None or not 1 <= max_time <= 14_400:
        return None, f"Row {i}: max_time_s must be a whole number of seconds from 1 to 14400"
    max_cost = _number(row.get("max_cost_usd"), 0.25, float)
    if max_cost is None or not 0 <= max_cost <= 1000:
        return None, f"Row {i}: max_cost_usd must be a number from 0 to 1000"
    return {
        "task_key": str(row["task_key"])[:50], "name": str(row["name"])[:200], "description": str(row["description"]),
        "category": str(row["category"])[:50], "difficulty": row["difficulty"], "eval_method": row["eval_method"],
        "eval_config": cfg, "split": split, "input_data": str(row.get("input_data") or ""),
        "reference_answer": str(row.get("reference_answer") or ""),
        "acceptance_criteria": str(row.get("acceptance_criteria") or ""),
        "expected_outcome": str(row.get("expected_outcome") or row.get("acceptance_criteria") or ""),
        "max_time_s": max_time, "max_cost_usd": max_cost,
    }, None


def _number(v, default, kind):
    """A numeric upload field: blank means the default, an explicit 0 stays 0, anything unreadable is None."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return default
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or (kind is int and f != int(f)):
        return None
    return kind(f)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _config_problem(method: str, cfg: dict) -> str | None:
    """What's wrong with a task's grading config, so a bad row is refused at upload rather than
    failing (or crashing the experiment) at grading time. None when it's usable."""
    if method == "exact_match":
        if not isinstance(cfg.get("answer"), str) or not cfg["answer"].strip():
            return "'answer' must be non-empty text"
    elif method == "numeric":
        if not _is_num(cfg.get("value")):
            return "'value' must be a number"
        if "tolerance" in cfg and (not _is_num(cfg["tolerance"]) or cfg["tolerance"] < 0):
            return "'tolerance' must be a number of 0 or more"
    elif method == "json_schema":
        schema = cfg.get("schema")
        if not isinstance(schema, dict):
            return "'schema' must be a JSON Schema object"
        try:
            jsonschema.validators.validator_for(schema).check_schema(schema)
        except jsonschema.SchemaError as e:
            return f"'schema' is not a valid JSON Schema: {e.message[:200]}"
        if "expected" in cfg and not isinstance(cfg["expected"], dict):
            return "'expected' must be an object of field values"
        if "expected_items" in cfg and (not isinstance(cfg["expected_items"], list)
                                        or not all(isinstance(x, dict) for x in cfg["expected_items"])):
            return "'expected_items' must be a list of objects"
    elif method == "contains_all":
        terms = cfg.get("terms")
        if not isinstance(terms, list) or not terms:
            return "'terms' must be a non-empty list"
        for t in terms:
            alts = t if isinstance(t, list) else [t]
            if not alts or not all(isinstance(a, str) and a.strip() for a in alts):
                return "each term must be non-empty text or a non-empty list of accepted spellings"
    elif method == "sql_result":
        if not isinstance(cfg.get("setup"), str) or not cfg["setup"].strip():
            return "'setup' must be the SQL that creates and fills the tables"
        if len(cfg["setup"]) > MAX_SQL_SETUP_CHARS:
            return f"'setup' is over {MAX_SQL_SETUP_CHARS:,} characters"
        exp = cfg.get("expected")
        if not isinstance(exp, list) or not all(isinstance(r, list) for r in exp):
            return "'expected' must be a list of rows, each a list of values"
        if "ordered" in cfg and not isinstance(cfg["ordered"], bool):
            return "'ordered' must be true or false"
    elif method == "unit_tests":
        tests = cfg.get("tests")
        if not isinstance(tests, list) or not tests or not all(isinstance(t, str) and t.strip() for t in tests):
            return "'tests' must be a non-empty list of test statements"
    return None


@router.post("/datasets/upload")
async def upload(name: str = Form(..., min_length=1, max_length=200), description: str = Form(""),
                 file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 2 MB")
    text = raw.decode("utf-8-sig", errors="replace")
    fname = (file.filename or "").lower()
    try:
        if fname.endswith(".json"):
            data = json.loads(text)
            rows = data["tasks"] if isinstance(data, dict) else data
        elif fname.endswith(".csv"):
            rows = list(csv.DictReader(io.StringIO(text)))
        else:
            raise HTTPException(400, "Upload a .csv or .json file")
    except (json.JSONDecodeError, KeyError, csv.Error) as e:
        raise HTTPException(400, f"Could not parse the file: {e}") from e
    if not isinstance(rows, list) or not rows:
        raise HTTPException(400, "The file has no tasks")
    if len(rows) > MAX_UPLOAD_TASKS:
        raise HTTPException(400, f"At most {MAX_UPLOAD_TASKS} tasks per upload")
    clean, errors, keys = [], [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errors.append(f"Row {i}: not an object")
            continue
        t, err = _validate_row(i, row)
        if err:
            errors.append(err)
        elif t["task_key"] in keys:
            errors.append(f"Row {i}: duplicate task_key {t['task_key']}")
        else:
            keys.add(t["task_key"])
            clean.append(t)
    if errors:
        raise HTTPException(422, {"message": "The dataset has problems", "errors": errors[:50]})
    version = (db.execute(select(func.max(Dataset.version)).where(Dataset.name == name)).scalar_one() or 0) + 1
    ds = Dataset(name=name, version=version, description=description, source="upload")
    db.add(ds)
    db.flush()
    for t in clean:
        db.add(BenchmarkTask(dataset_id=ds.id, **t))
    db.add(AuditLog(action="dataset.upload", entity="dataset", entity_id=ds.id, details={"tasks": len(clean)}))
    track(db, "dataset_uploaded", dataset_id=ds.id, tasks=len(clean))
    db.commit()
    return {"id": ds.id, "version": version, "tasks": len(clean)}


def config_dict(c: AgentConfiguration) -> dict:
    return {"id": c.id, "name": c.name, "architecture": c.architecture, "version": c.version, "spec": c.spec,
            "builtin": c.builtin, "agents": len(c.spec.get("roles", [])), "created_at": c.created_at.isoformat()}


@router.get("/agent-configs")
def agent_configs(db: Session = Depends(get_db)):
    # Imported tools' rosters (LoLo, 9to5) describe imported runs; Yardstick can't run them.
    return [config_dict(c) for c in db.execute(select(AgentConfiguration).where(
        AgentConfiguration.architecture.not_in(("lolo", "9to5", "routed_import"))).order_by(
        AgentConfiguration.builtin.desc(), AgentConfiguration.name, AgentConfiguration.version)).scalars()]


@router.get("/agent-configs/{cid}")
def agent_config(cid: int, db: Session = Depends(get_db)):
    c = db.get(AgentConfiguration, cid)
    if c is None:
        raise HTTPException(404, "Configuration not found")
    return config_dict(c)


class ConfigBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    spec: dict


def _with_stages(spec: dict) -> tuple[dict, list[str]]:
    """Custom workflows from the editor send roles and dependencies; stages come from the graph."""
    spec = dict(spec)
    try:
        spec["stages"] = stages_from_graph(spec.get("roles", []))
    except (ValueError, KeyError, TypeError) as e:
        return spec, [str(e) if isinstance(e, ValueError) else "Every agent needs a name."]
    return spec, validate_spec(spec)


@router.post("/agent-configs/validate")
def validate_config(body: ConfigBody):
    spec, problems = _with_stages(body.spec)
    return {"valid": not problems, "problems": problems, "stages": spec.get("stages", [])}


@router.post("/agent-configs")
def create_config(body: ConfigBody, db: Session = Depends(get_db)):
    spec, problems = _with_stages(body.spec)
    body.spec = spec
    if problems:
        raise HTTPException(422, {"message": "The architecture is not valid", "errors": problems})
    version = (db.execute(select(func.max(AgentConfiguration.version)).where(
        AgentConfiguration.name == body.name)).scalar_one() or 0) + 1
    c = AgentConfiguration(name=body.name, architecture="custom", version=version, spec=body.spec, builtin=False)
    db.add(c)
    db.flush()
    db.add(AuditLog(action="agent_config.create", entity="agent_configuration", entity_id=c.id,
                    details={"version": version}))
    track(db, "agent_config_saved", agent_configuration_id=c.id, version=version)
    db.commit()
    return config_dict(c)
