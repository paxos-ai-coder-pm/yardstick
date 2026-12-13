"""Background worker: an asyncio task inside the API process that claims jobs
from the jobs table. Jobs left 'running' by a crash are re-queued at startup."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select, update

from ..db import engine, session_scope
from ..models import Experiment, Job
from .executor import execute_experiment

log = logging.getLogger("yardstick.worker")

def _autonomous(payload):
    from ..autonomous import execute

    return execute(payload["run_id"])


HANDLERS = {"run_experiment": lambda payload: execute_experiment(payload["experiment_id"]),
            "autonomous_run": _autonomous}


def recover() -> int:
    """Re-queue work interrupted by a restart. Returns the number of jobs re-queued."""
    with session_scope() as db:
        n = db.execute(update(Job).where(Job.status == "running").values(status="queued")).rowcount
        db.execute(update(Experiment).where(Experiment.status == "running").values(status="queued"))
        from ..models import AutonomousRun

        db.execute(update(AutonomousRun).where(AutonomousRun.status == "running").values(status="queued"))
    return n or 0


def claim() -> Job | None:
    with session_scope() as db:
        q = select(Job).where(Job.status == "queued").order_by(Job.id).limit(1)
        if engine().dialect.name == "postgresql":
            q = q.with_for_update(skip_locked=True)
        job = db.execute(q).scalar_one_or_none()
        if job is None:
            return None
        job.status = "running"
        job.attempts += 1
        job.locked_at = datetime.now(UTC)
        db.flush()
        db.expunge(job)
        return job


async def run_one(job: Job) -> None:
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise ValueError(f"Unknown job kind {job.kind}")
        await handler(job.payload)
        status, error = "done", None
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", job.id)
        status, error = "failed", f"{type(e).__name__}: {e}"[:2000]
        if job.kind == "autonomous_run":
            from ..models import AutonomousRun

            with session_scope() as db:
                r = db.get(AutonomousRun, job.payload["run_id"])
                if r and r.status in ("queued", "running"):
                    r.status, r.stop_reason = "failed", error
        if job.kind == "run_experiment":
            with session_scope() as db:
                exp = db.get(Experiment, job.payload["experiment_id"])
                if exp:
                    exp.status, exp.status_note = "failed", error
    with session_scope() as db:
        j = db.get(Job, job.id)
        j.status, j.error = status, error


async def worker_loop(stop: asyncio.Event, poll_s: float = 1.0) -> None:
    recovered = recover()
    if recovered:
        log.info("re-queued %s interrupted jobs", recovered)
    while not stop.is_set():
        job = await asyncio.to_thread(claim)
        if job is None:
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_s)
            except TimeoutError:
                pass
            continue
        await run_one(job)
