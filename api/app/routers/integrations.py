"""Read-only importers for LoLo and 9to5."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..importers import SOURCES, SUBSCRIPTION_NOTE, run_import
from ..product_analytics import track
from ..models import AuditLog, Experiment, ExperimentRun

router = APIRouter(prefix="/api", tags=["integrations"])


def _path(source: str) -> str:
    s = get_settings()
    return s.lolo_path if source == "lolo" else s.ninetofive_path


def _found(source: str, path: str) -> bool:
    p = Path(path)
    return (p / "projects").is_dir() if source == "lolo" else (p / ".claude" / "team" / "history.json").is_file()


@router.get("/imports")
def imports(db: Session = Depends(get_db)):
    out = []
    for key, name in SOURCES.items():
        path = _path(key)
        runs = db.execute(select(func.count()).where(ExperimentRun.data_source == "imported",
                                                     ExperimentRun.source_system == key)).one()
        succeeded = db.execute(select(func.count()).where(ExperimentRun.data_source == "imported",
                                                          ExperimentRun.source_system == key,
                                                          ExperimentRun.status == "succeeded")).scalar_one()
        exps = db.execute(select(Experiment.id, Experiment.name).where(Experiment.data_source == "imported",
                                                                       Experiment.source_system == key)).all()
        last = db.execute(select(AuditLog).where(AuditLog.action == "import").order_by(AuditLog.id.desc())).scalars()
        last = next((a for a in last if (a.details or {}).get("source") == name), None)
        out.append({"key": key, "name": name, "path": path, "found": _found(key, path), "runs": runs[0],
                    "succeeded": succeeded, "experiments": [{"id": i, "name": n} for i, n in exps],
                    "last_import": None if last is None else {"at": last.created_at.isoformat(), **last.details},
                    "cost": SUBSCRIPTION_NOTE,
                    "reads": ["projects/*/experiments.jsonl", "projects/*/metric.json", "projects/*/runner_state.json",
                              "projects/*/sessions/*.jsonl"] if key == "lolo" else
                             [".claude/team/history.json", ".claude/team/runs/*.jsonl"]})
    return out


class ImportBody(BaseModel):
    path: str | None = Field(None, max_length=1000)


@router.post("/imports/{source}")
def do_import(source: str, body: ImportBody = ImportBody(), db: Session = Depends(get_db)):
    if source not in SOURCES:
        raise HTTPException(404, "Unknown source. Use lolo or 9to5.")
    path = body.path or _path(source)
    if not _found(source, path):
        raise HTTPException(400, f"Couldn't find {SOURCES[source]} data in {path}.")
    try:
        result = run_import(db, source, path)
    except (OSError, ValueError) as e:
        db.rollback()
        raise HTTPException(400, f"Import failed: {e}") from e
    track(db, "import_completed", source=source, runs=result.get("runs"))
    db.commit()
    return result
