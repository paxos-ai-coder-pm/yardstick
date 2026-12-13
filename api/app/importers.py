"""Read-only importers for LoLo (loop_agent) and 9to5 (vikrants-dev-studio).

Both tools run Claude Code on the user's Claude subscription, so their runs have no metered
cost: cost_usd stays None and cost_basis is "subscription". The list-price figure Claude Code
prints in its logs is kept in reported_cost_usd for information only and never counted as spend.

The importers only ever open files for reading. They never write, move or lock anything in the
source folders. Importing again updates existing rows (matched by external_id) instead of
adding duplicates.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    AgentConfiguration,
    AuditLog,
    BenchmarkTask,
    Dataset,
    EvaluationResult,
    ExecutionTrace,
    Experiment,
    ExperimentArm,
    ExperimentRun,
)

SOURCES = {"lolo": "LoLo", "9to5": "9to5"}
SUBSCRIPTION_NOTE = "subscription (not metered)"

LOLO_SPEC = {
    "roles": [{"name": "builder", "title": "LoLo builder", "depends_on": [],
               "system": "LoLo's builder agent: one Claude Code session per experiment, following the project's "
                         "program.md. Imported; Yardstick does not run it."}],
    "stages": [["builder"]], "final_role": "builder", "imported": True,
}

# 9to5's team (tools/team-office/lib.mjs AGENTS), in pipeline order. The lead orchestrates.
NINE_ROLES = [
    ("lead", "Lead", []),
    ("architect", "Architect", ["lead"]),
    ("dev_1", "Dev 1", ["architect"]),
    ("dev_2", "Dev 2", ["architect"]),
    ("tester_api", "Tester (API)", ["dev_1", "dev_2"]),
    ("tester_ui", "Tester (UI)", ["dev_1", "dev_2"]),
    ("tester_edge", "Tester (edge cases)", ["dev_1", "dev_2"]),
    ("reviewer", "Reviewer", ["tester_api", "tester_ui", "tester_edge"]),
]
NINE_SPEC = {
    "roles": [{"name": n, "title": t, "depends_on": d,
               "system": f"9to5's {t.lower()}. Imported; Yardstick does not run it."} for n, t, d in NINE_ROLES],
    "stages": [["lead"], ["architect"], ["dev_1", "dev_2"], ["tester_api", "tester_ui", "tester_edge"], ["reviewer"]],
    "final_role": "reviewer", "imported": True,
}


# ---------------------------------------------------------------- reading helpers (read-only)

def _read_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read_jsonl(path: Path) -> tuple[list[dict], int]:
    """Lines that parse as JSON objects, and the count of lines that didn't."""
    rows, bad = [], 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    return rows, bad


def _ts(v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            return datetime.fromtimestamp(float(v) / 1000, UTC)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except ValueError:
        return None


def _usage_tokens(result: dict) -> tuple[int, int, int, list[str]]:
    """(input incl. cache, output, cached input, models) from a stream-json result line."""
    tin = tout = cached = 0
    models = []
    mu = result.get("modelUsage") or {}
    if mu:
        for m, u in mu.items():
            models.append(m)
            cr = int(u.get("cacheReadInputTokens") or 0)
            tin += int(u.get("inputTokens") or 0) + int(u.get("cacheCreationInputTokens") or 0) + cr
            tout += int(u.get("outputTokens") or 0)
            cached += cr
    else:
        u = result.get("usage") or {}
        cr = int(u.get("cache_read_input_tokens") or 0)
        tin = int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + cr
        tout = int(u.get("output_tokens") or 0)
        cached = cr
    return tin, tout, cached, models


# ---------------------------------------------------------------- shared upsert helpers

def _dataset(db: Session, source: str) -> Dataset:
    name = f"Imported: {SOURCES[source]}"
    ds = db.execute(select(Dataset).where(Dataset.name == name)).scalar_one_or_none()
    if ds is None:
        ds = Dataset(name=name, version=1, source="import",
                     description=f"Work items imported read-only from {SOURCES[source]}. Not a benchmark.")
        db.add(ds)
        db.flush()
    return ds


def _config(db: Session, source: str) -> AgentConfiguration:
    name = "LoLo builder loop" if source == "lolo" else "9to5 team"
    c = db.execute(select(AgentConfiguration).where(AgentConfiguration.name == name)).scalar_one_or_none()
    if c is None:
        c = AgentConfiguration(name=name, architecture=source, version=1, builtin=True,
                               spec=LOLO_SPEC if source == "lolo" else NINE_SPEC)
        db.add(c)
        db.flush()
    return c


def _task(db: Session, ds: Dataset, key: str, name: str, description: str, category: str) -> BenchmarkTask:
    t = db.execute(select(BenchmarkTask).where(BenchmarkTask.dataset_id == ds.id,
                                               BenchmarkTask.task_key == key)).scalar_one_or_none()
    if t is None:
        t = BenchmarkTask(dataset_id=ds.id, task_key=key, category=category, difficulty="intermediate",
                          eval_method="imported", split="imported")
        db.add(t)
    t.name, t.description = name[:200], description
    db.flush()
    return t


def _experiment(db: Session, source: str, external: str, name: str, description: str, ds: Dataset,
                cfg: AgentConfiguration, model_label: str, extra: dict) -> tuple[Experiment, ExperimentArm]:
    e = db.execute(select(Experiment).where(Experiment.data_source == "imported",
                                            Experiment.source_system == source,
                                            Experiment.description.like(f"%[{external}]%"))).scalar_one_or_none()
    if e is None:
        e = Experiment(name=name, data_source="imported", source_system=source, dataset_id=ds.id, status="completed",
                       description="", config={})
        db.add(e)
        db.flush()
        db.add(ExperimentArm(experiment_id=e.id, agent_configuration_id=cfg.id, provider_key=f"import-{source}",
                             model_id=model_label, label=f"{cfg.name} · {model_label}", is_baseline=True,
                             config_snapshot={"spec": cfg.spec, "version": 1, "name": cfg.name}))
        db.flush()
        db.refresh(e)
    e.name = name
    e.description = f"{description} [{external}]"
    e.config = {"source": SOURCES[source], "imported_at": datetime.now(UTC).isoformat(), "cost": SUBSCRIPTION_NOTE,
                **extra}
    return e, e.arms[0]


def _run(db: Session, exp: Experiment, arm: ExperimentArm, task: BenchmarkTask, external: str, order: int) -> ExperimentRun:
    r = db.execute(select(ExperimentRun).where(ExperimentRun.data_source == "imported",
                                               ExperimentRun.external_id == external)).scalar_one_or_none()
    if r is None:
        r = ExperimentRun(experiment_id=exp.id, arm_id=arm.id, task_id=task.id, repetition=1, order_index=order,
                          data_source="imported", external_id=external)
        db.add(r)
        db.flush()
    else:
        db.query(ExecutionTrace).filter(ExecutionTrace.run_id == r.id).delete()
        db.query(EvaluationResult).filter(EvaluationResult.run_id == r.id).delete()
    r.source_system = exp.source_system
    r.cost_basis, r.cost_usd, r.cost_verified = "subscription", None, True
    return r


# ---------------------------------------------------------------- LoLo

def import_lolo(db: Session, root: str | Path) -> dict:
    root = Path(root)
    projects_dir = root / "projects"
    if not projects_dir.is_dir():
        raise FileNotFoundError(f"No projects/ folder in {root}")
    ds, cfg = _dataset(db, "lolo"), _config(db, "lolo")
    out = {"source": "LoLo", "path": str(root), "projects": 0, "runs": 0, "skipped_lines": 0, "warnings": []}
    for proj in sorted(p for p in projects_dir.iterdir() if p.is_dir()):
        log = proj / "experiments.jsonl"
        if not log.is_file():
            continue
        entries, bad = _read_jsonl(log)
        out["skipped_lines"] += bad
        metric = _read_json(proj / "metric.json") if (proj / "metric.json").is_file() else {}
        state = _read_json(proj / "runner_state.json") if (proj / "runner_state.json").is_file() else {}
        sessions: dict[str, list[dict]] = {}
        for s in state.get("sessions", []):
            sessions.setdefault(str(s.get("label")), []).append(s)
        model = state.get("model_used") or state.get("model") or None
        unit = (metric.get("unit") or "").lower()
        percent = "%" in unit or "percent" in unit
        higher = metric.get("direction", "higher") == "higher"
        exp, arm = _experiment(
            db, "lolo", f"lolo:{proj.name}", f"LoLo: {proj.name}",
            f"LoLo project {proj.name}. Metric: {metric.get('name', 'metric')} ({metric.get('unit', '')}, "
            f"{metric.get('direction', 'higher')} is better). Kept changes improved it; discarded ones were reverted.",
            ds, cfg, "claude (subscription)",
            {"metric": metric, "project": proj.name, "model": model, "path": str(proj)})
        out["projects"] += 1
        for i, ent in enumerate(entries):
            eid = ent.get("id", i + 1)
            label = "exp_001_baseline" if str(eid) == "1" else f"exp_{int(eid):03d}" if str(eid).isdigit() else str(eid)
            sess = sessions.get(label) or ([] if str(eid) != "1" else sessions.get("exp_001", []))
            # Token usage and model from the session log, when it's there.
            tin = tout = cached = 0
            models: list[str] = []
            sess_file = proj / "sessions" / f"{label}.jsonl"
            if sess_file.is_file():
                rows, _ = _read_jsonl(sess_file)
                results = [r for r in rows if r.get("type") == "result"]
                if results:
                    tin, tout, cached, models = _usage_tokens(results[-1])
            task = _task(db, ds, f"LOLO-{proj.name[:28]}-{eid}", ent.get("hypothesis") or f"Experiment {eid}",
                         ent.get("hypothesis") or "", "lolo")
            run = _run(db, exp, arm, task, f"lolo:{proj.name}:{eid}", i)
            kept = ent.get("decision") == "kept"
            seconds = sum(float(s.get("seconds") or 0) for s in sess) or float(ent.get("duration_seconds") or 0)
            failed_attempts = [s for s in sess if s.get("exit") not in (0, None)]
            when = _ts(ent.get("timestamp"))
            run.status = "succeeded" if kept else "failed"
            run.success = kept
            mval = ent.get("metric")
            run.quality_score = (float(mval) / 100 if higher else None) if percent and mval is not None else None
            run.grading_confidence = "imported"
            run.failure_type = None if kept else "failed_acceptance_criteria"
            run.error = None if kept else (ent.get("notes") or "Discarded by LoLo's runner")[:1000]
            run.latency_ms = seconds * 1000
            run.input_tokens, run.output_tokens = tin, tout
            run.retries = len(failed_attempts)
            reported = [s.get("cost_usd") for s in sess if s.get("cost_usd")]
            run.reported_cost_usd = float(sum(reported)) if reported else None
            run.finished_at = when
            run.started_at = when - timedelta(seconds=seconds) if when and seconds else when
            run.final_output = ent.get("notes") or ""
            run.extra = {"source": "LoLo", "project": proj.name, "experiment_id": eid, "decision": ent.get("decision"),
                         "metric": mval, "best_so_far": ent.get("best_so_far"), "metric_name": metric.get("name"),
                         "metric_unit": metric.get("unit"), "tests_passed": ent.get("tests_passed"),
                         "tests_total": ent.get("tests_total"), "commit": ent.get("commit"),
                         "files_changed": ent.get("files_changed") or [], "verified": ent.get("verified"),
                         "evaluation_seconds": ent.get("duration_seconds"), "sessions": len(sess),
                         "models": models, "cost": SUBSCRIPTION_NOTE}
            log_entries = [{"attempt": k + 1, "latency_ms": float(s.get("seconds") or 0) * 1000,
                            "outcome": "ok" if s.get("exit") in (0, None) else "error",
                            "error": None if s.get("exit") in (0, None) else f"Claude Code exited with {s.get('exit')}",
                            "turns": s.get("turns")} for k, s in enumerate(sess)]
            db.add(ExecutionTrace(
                run_id=run.id, agent_role="builder", stage_index=0, step_index=0,
                status="completed", model=", ".join(models) or (model or "claude"), depends_on=[],
                input_messages=[{"role": "user", "content": ent.get("hypothesis") or ""}], output=ent.get("notes") or "",
                input_tokens=tin, output_tokens=tout, cached_input_tokens=cached, cost_usd=None,
                latency_ms=seconds * 1000, attempts=max(1, len(sess)), attempt_log=log_entries,
                started_offset_ms=0.0, finished_offset_ms=seconds * 1000, started_at=run.started_at or datetime.now(UTC),
                finished_at=run.finished_at))
            tp, tt = ent.get("tests_passed"), ent.get("tests_total")
            db.add(EvaluationResult(
                run_id=run.id, method="imported", dimension="primary",
                score=run.quality_score, passed=kept, confidence="imported", evaluator_model="LoLo runner",
                details={"decision": ent.get("decision"), "metric": mval, "best_so_far": ent.get("best_so_far"),
                         "tests": f"{tp}/{tt}" if tt else None, "verified": ent.get("verified")}))
            out["runs"] += 1
        exp.started_at = min((_aware(r.started_at) for r in exp_runs(db, exp) if r.started_at), default=None)
        exp.finished_at = max((_aware(r.finished_at) for r in exp_runs(db, exp) if r.finished_at), default=None)
        exp.created_at = exp.started_at or exp.created_at
    return out


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)  # SQLite returns naive datetimes


def exp_runs(db: Session, exp: Experiment) -> list[ExperimentRun]:
    db.flush()
    return list(db.execute(select(ExperimentRun).where(ExperimentRun.experiment_id == exp.id)).scalars())


# ---------------------------------------------------------------- 9to5

NINE_ROLE_MAP = {"architect": "architect", "dev-1": "dev_1", "dev-2": "dev_2", "tester-api": "tester_api",
                 "tester-ui": "tester_ui", "tester-edge": "tester_edge", "reviewer": "reviewer"}


def _nine_steps(rows: list[dict], started: datetime | None) -> list[dict]:
    """Per-agent steps from a 9to5 run log: tokens, model, first and last message time, outcome."""
    steps: dict[str, dict] = {}

    def step(role: str) -> dict:
        return steps.setdefault(role, {"role": role, "in": 0, "out": 0, "cached": 0, "models": set(), "first": None,
                                       "last": None, "status": "completed", "summary": "", "prompt": "", "spawns": 0})

    tool_role: dict[str, str] = {}
    seen: dict[str, tuple] = {}
    for r in rows:
        if r.get("type") == "system" and r.get("subtype") == "task_started" and r.get("subagent_type"):
            role = NINE_ROLE_MAP.get(r["subagent_type"], r["subagent_type"].replace("-", "_"))
            tool_role[r.get("tool_use_id") or ""] = role
            s = step(role)
            s["spawns"] += 1
            if not s["prompt"]:
                s["prompt"] = (r.get("prompt") or r.get("description") or "")[:4000]
        if r.get("type") == "system" and r.get("subtype") == "task_notification":
            role = tool_role.get(r.get("tool_use_id") or "")
            if role:
                s = step(role)
                if r.get("status") not in ("completed", None):
                    s["status"] = "failed"
                s["summary"] = (r.get("summary") or "")[:4000]
                u = r.get("usage") or {}
                s["duration_ms"] = s.get("duration_ms", 0) + float(u.get("duration_ms") or 0)
                s["tool_uses"] = s.get("tool_uses", 0) + int(u.get("tool_uses") or 0)
        if r.get("type") != "assistant":
            continue
        sub = r.get("subagent_type")
        role = NINE_ROLE_MAP.get(sub, sub.replace("-", "_")) if sub else ("lead" if not r.get("parent_tool_use_id")
                                                                           else tool_role.get(r["parent_tool_use_id"], "lead"))
        s = step(role)
        msg = r.get("message") or {}
        u = msg.get("usage") or {}
        # One API message arrives as several events (one per content block) repeating its usage;
        # count each message once, with the largest output count seen for it.
        mid = msg.get("id") or r.get("uuid")
        prev = seen.get(mid)
        cr = int(u.get("cache_read_input_tokens") or 0)
        cur = (int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + cr,
               int(u.get("output_tokens") or 0), cr)
        if prev is None:
            seen[mid] = (role, cur)
            s["in"] += cur[0]
            s["cached"] += cur[2]
        if msg.get("model"):
            s["models"].add(msg["model"])
        t = _ts(r.get("timestamp"))
        if t:
            s["first"] = t if s["first"] is None or t < s["first"] else s["first"]
            s["last"] = t if s["last"] is None or t > s["last"] else s["last"]
    order = {n: i for i, (n, _, _) in enumerate(NINE_ROLES)}
    out = []
    for s in sorted(steps.values(), key=lambda x: (order.get(x["role"], 99), x["first"] or datetime.max.replace(tzinfo=UTC))):
        s["models"] = sorted(s["models"])
        if started and s["first"]:
            s["start_ms"] = max(0.0, (s["first"] - started).total_seconds() * 1000)
            s["end_ms"] = max(s["start_ms"], ((s["last"] or s["first"]) - started).total_seconds() * 1000)
        out.append(s)
    return out


def import_9to5(db: Session, root: str | Path) -> dict:
    root = Path(root)
    team = root / ".claude" / "team"
    hist_file = team / "history.json"
    if not hist_file.is_file():
        raise FileNotFoundError(f"No .claude/team/history.json in {root}")
    history = _read_json(hist_file)
    if isinstance(history, dict):
        history = history.get("runs", [])
    ds, cfg = _dataset(db, "9to5"), _config(db, "9to5")
    exp, arm = _experiment(db, "9to5", "9to5:jobs", "9to5: job history",
                           "Jobs run by 9to5's eight-agent team (lead, architect, two devs, testers, reviewer) "
                           "through Claude Code on the user's subscription.", ds, cfg, "claude (subscription)",
                           {"path": str(team)})
    out = {"source": "9to5", "path": str(root), "jobs": 0, "runs": 0, "skipped_lines": 0, "warnings": []}
    for i, job in enumerate(sorted(history, key=lambda j: str(j.get("startedAt")))):
        jid = str(job.get("id"))
        started, ended = _ts(job.get("startedAt")), _ts(job.get("endedAt"))
        log_path = team / "runs" / f"{jid}.jsonl"
        rows: list[dict] = []
        if log_path.is_file():
            rows, bad = _read_jsonl(log_path)
            out["skipped_lines"] += bad
        else:
            out["warnings"].append(f"No run log for job {jid}; imported without per-agent detail.")
        results = [r for r in rows if r.get("type") == "result"]
        tin, tout, cached, models = _usage_tokens(results[-1]) if results else (0, 0, 0, [])
        task = _task(db, ds, f"9TO5-{jid}"[:50], f"{job.get('project', '')}: {job.get('title') or job.get('task', '')}",
                     job.get("task") or "", "9to5")
        run = _run(db, exp, arm, task, f"9to5:{jid}", i)
        ok = job.get("status") == "finished"
        run.status, run.success = ("succeeded", True) if ok else ("failed", False)
        run.quality_score = None
        run.grading_confidence = "imported"
        err = job.get("error") or ""
        run.failure_type = None if ok else ("incomplete_task" if "stopped early" in err or "board still" in err
                                            else "failed_acceptance_criteria")
        run.error = None if ok else (err or f"Job ended with status {job.get('status')}")[:1000]
        active = float(job.get("activeMs") or 0)
        run.latency_ms = active or ((ended - started).total_seconds() * 1000 if started and ended else None)
        run.started_at, run.finished_at = started, ended
        run.input_tokens, run.output_tokens = tin, tout
        run.retries = max(0, int(job.get("attempts") or 1) - 1)
        costs = [r.get("total_cost_usd") for r in results if r.get("total_cost_usd")]
        run.reported_cost_usd = float(max(costs)) if costs else None
        run.final_output = job.get("summary") or ""
        run.extra = {"source": "9to5", "project": job.get("project"), "job_id": jid, "status": job.get("status"),
                     "attempts": job.get("attempts"), "size": job.get("size"), "light_team": job.get("lightTeam"),
                     "task_count": job.get("taskCount"), "build_ms": job.get("buildMs"), "active_ms": job.get("activeMs"),
                     "models": models, "log_found": log_path.is_file(), "cost": SUBSCRIPTION_NOTE,
                     "token_note": "Run totals come from the run log's final result line (Claude Code reports "
                                   "cumulative usage). Per-agent input tokens are summed from each agent's messages; "
                                   "per-agent output tokens are not in the log, so agents show 0 output and only the "
                                   "run total is exact."}
        for k, s in enumerate(_nine_steps(rows, started)):
            failed_step = s["status"] == "failed"
            db.add(ExecutionTrace(
                run_id=run.id, agent_role=s["role"],
                stage_index=next((si for si, st in enumerate(NINE_SPEC["stages"]) if s["role"] in st), 0),
                step_index=k, status="failed" if failed_step else "completed", model=", ".join(s["models"]) or "claude",
                depends_on=next((r["depends_on"] for r in NINE_SPEC["roles"] if r["name"] == s["role"]), []),
                input_messages=[{"role": "user", "content": s["prompt"]}] if s["prompt"] else [],
                output=s["summary"], input_tokens=s["in"], output_tokens=0, cached_input_tokens=s["cached"],
                cost_usd=None, latency_ms=s.get("duration_ms") or (s.get("end_ms", 0) - s.get("start_ms", 0)),
                attempts=max(1, s["spawns"]),
                attempt_log=[{"attempt": n + 1, "outcome": "ok" if s["status"] != "failed" else "error",
                              "tool_uses": s.get("tool_uses")} for n in range(max(1, s["spawns"]))] if s["role"] != "lead" else [], started_offset_ms=s.get("start_ms"), finished_offset_ms=s.get("end_ms"),
                started_at=s["first"] or started or datetime.now(UTC), finished_at=s["last"],
                failure_type="incomplete_task" if failed_step else None,
                error="The agent's task ended without completing" if failed_step else None))
        db.add(EvaluationResult(run_id=run.id, method="imported", dimension="primary", score=None, passed=ok,
                                confidence="imported", evaluator_model="9to5 job status",
                                details={"status": job.get("status"), "error": err or None,
                                         "summary": (job.get("summary") or "")[:1500]}))
        out["jobs"] += 1
        out["runs"] += 1
    runs = exp_runs(db, exp)
    exp.started_at = min((_aware(r.started_at) for r in runs if r.started_at), default=None)
    exp.finished_at = max((_aware(r.finished_at) for r in runs if r.finished_at), default=None)
    exp.created_at = exp.started_at or exp.created_at
    return out


def run_import(db: Session, source: str, path: str) -> dict:
    result = import_lolo(db, path) if source == "lolo" else import_9to5(db, path)
    db.flush()
    from .failures import record_analysis

    for r in db.execute(select(ExperimentRun).where(ExperimentRun.data_source == "imported",
                                                    ExperimentRun.source_system == source,
                                                    ExperimentRun.status == "failed")).scalars():
        record_analysis(db, r)
    db.add(AuditLog(action="import", entity="experiment", details=result))
    return result
