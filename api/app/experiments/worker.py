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
        finished = datetime.now(UTC)
        if job.kind == "autonomous_run":
            from ..models import AutonomousRun

            with session_scope() as db:
                r = db.get(AutonomousRun, job.payload["run_id"])
                if r and r.status in ("queued", "running"):
                    r.status, r.stop_reason, r.finished_at = "failed", error, finished
        if job.kind == "run_experiment":
            with session_scope() as db:
                exp = db.get(Experiment, job.payload["experiment_id"])
                if exp and exp.status not in ("completed", "cancelled", "budget_exhausted"):
                    exp.status, exp.status_note, exp.finished_at = "failed", error, finished
    await _with_retries(lambda: _finish_job(job.id, status, error))


def _finish_job(job_id: int, status: str, error: str | None) -> None:
    with session_scope() as db:
        j = db.get(Job, job_id)
        j.status, j.error = status, error


async def _with_retries(fn, attempts: int = 5, first_delay: float = 0.5):
    """Run a database write, retrying transient errors with backoff."""
    delay = first_delay
    for i in range(attempts):
        try:
            return await asyncio.to_thread(fn)
        except Exception:  # noqa: BLE001
            if i == attempts - 1:
                raise
            log.warning("database write failed; retrying in %.1fs", delay, exc_info=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


# Read by /api/health so a stalled queue shows up even though the API itself still answers.
WORKER_STATE: dict = {"running": False, "last_poll": None, "last_error": None, "consecutive_errors": 0}


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def worker_loop(stop: asyncio.Event, poll_s: float = 1.0, max_backoff_s: float = 60.0) -> None:
    """Claims and runs jobs until stopped. A database error (in recovery, claiming or a final
    write) is logged and retried with backoff instead of ending the loop."""
    WORKER_STATE.update(running=True, last_error=None, consecutive_errors=0)
    recovered_done = False
    backoff = poll_s
    try:
        while not stop.is_set():
            try:
                if not recovered_done:
                    recovered = await asyncio.to_thread(recover)
                    recovered_done = True
                    if recovered:
                        log.info("re-queued %s interrupted jobs", recovered)
                job = await asyncio.to_thread(claim)
                WORKER_STATE.update(last_poll=datetime.now(UTC).isoformat(), consecutive_errors=0)
                backoff = poll_s
                if job is None:
                    await _wait(stop, poll_s)
                    continue
                await run_one(job)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - keep the queue alive through transient failures
                log.exception("worker loop error; retrying in %.1fs", backoff)
                WORKER_STATE["last_error"] = f"{type(e).__name__}: {e}"[:500]
                WORKER_STATE["consecutive_errors"] += 1
                await _wait(stop, backoff)
                backoff = min(backoff * 2, max_backoff_s)
    finally:
        WORKER_STATE["running"] = False
