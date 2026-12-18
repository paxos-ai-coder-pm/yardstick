"""Metrics for comparisons and the dashboard.

Headline success and quality numbers leave out runs graded by a low-confidence
judge (a local judge, or a model judging itself). Those runs are counted and
shown separately.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .stats import (
    MIN_PAIRED_TASKS,
    bootstrap_ci,
    bootstrap_percentile_ci,
    bootstrap_ratio_ci,
    paired_tests,
)
from .models import (
    AgentConfiguration,
    BenchmarkTask,
    ExecutionTrace,
    Experiment,
    ExperimentArm,
    ExperimentRun,
    OptimizationRecommendation,
)

# Left out of headline success and quality: weak graders, and gradings that broke.
LOW_CONFIDENCE = {"judge_low_confidence", "self_judged", "grading_failed"}
ATTEMPTED = {"succeeded", "failed"}
MIN_TASKS_PER_ARM = MIN_PAIRED_TASKS


def pct(values: list[float], q: float) -> float | None:
    return float(np.percentile(values, q)) if values else None


def safe_div(a: float | None, b: float | None) -> float | None:
    if a is None or b in (None, 0):
        return None
    return a / b


def run_metrics(runs: list[dict], full_ci: bool = False, ci: bool | str = True) -> dict:
    """full_ci adds bootstrap CIs for cost per success and P50 latency (slower; used in comparisons).
    ci=False skips the success and quality CIs too, and ci="success" keeps only the success CI, for
    summaries that don't show the others."""
    attempted = [r for r in runs if r["status"] in ATTEMPTED]
    headline = [r for r in attempted if r["grading_confidence"] not in LOW_CONFIDENCE]
    low_conf = [r for r in attempted if r["grading_confidence"] in LOW_CONFIDENCE]
    succ = [1.0 if r["success"] else 0.0 for r in headline]
    qual = [r["quality_score"] for r in headline if r["quality_score"] is not None]
    lat = [r["latency_ms"] for r in attempted if r["latency_ms"] is not None]
    costs = [r["cost_usd"] for r in attempted]
    cost_known = all(c is not None for c in costs)
    total_cost = float(sum(c for c in costs if c is not None))
    successes_all = sum(1 for r in attempted if r["success"])
    tasks = {r["task_id"] for r in attempted}
    failures = Counter(r["failure_type"] for r in runs if r["status"] in ("failed", "budget_exhausted") and r["failure_type"])
    return {
        "runs": len(runs),
        "attempted": len(attempted),
        "headline_runs": len(headline),
        "low_confidence_runs": len(low_conf),
        "successes": successes_all,
        "success_rate": float(np.mean(succ)) if succ else None,
        "success_rate_ci": bootstrap_ci(succ) if ci else None,
        "quality": float(np.mean(qual)) if qual else None,
        "quality_ci": bootstrap_ci(qual) if ci is True else None,
        "total_cost_usd": total_cost,
        "cost_complete": cost_known,
        "cost_verified": all(r["cost_verified"] for r in attempted) if attempted else True,
        "cost_per_attempt": safe_div(total_cost, len(attempted)),
        "cost_per_success": safe_div(total_cost, successes_all),
        "cost_per_success_ci": bootstrap_ratio_ci([r["cost_usd"] for r in attempted],
                                                  [1.0 if r["success"] else 0.0 for r in attempted])
        if full_ci and cost_known and successes_all else None,
        "latency_mean_ms": float(np.mean(lat)) if lat else None,
        "latency_p50_ms": pct(lat, 50),
        "latency_p50_ci": bootstrap_percentile_ci(lat, 50) if full_ci else None,
        "latency_p95_ms": pct(lat, 95),
        "latency_p99_ms": pct(lat, 99),
        "latency_max_ms": max(lat) if lat else None,
        "input_tokens": sum(r["input_tokens"] for r in attempted),
        "output_tokens": sum(r["output_tokens"] for r in attempted),
        "failure_rate": safe_div(sum(1 for r in attempted if not r["success"]), len(attempted)),
        "retry_rate": safe_div(sum(1 for r in attempted if r["retries"]), len(attempted)),
        "failures": dict(failures),
        "tasks": len(tasks),
        "insufficient_sample": len(tasks) < MIN_TASKS_PER_ARM,
        # Imported runs on a subscription have no metered cost; say so rather than "unpriced".
        "cost_basis": "subscription" if attempted and all(r.get("cost_basis") == "subscription" for r in attempted)
        else "metered",
        "reported_cost_usd": sum(r.get("reported_cost_usd") or 0 for r in attempted) or None,
    }


def load_runs(db: Session, source: str, f: dict | None = None) -> list[dict]:
    f = f or {}
    # Only the columns metrics need: run rows also hold final outputs and errors, which can be large.
    R, A, T, E = ExperimentRun, ExperimentArm, BenchmarkTask, Experiment
    cols = (R.id, E.id.label("experiment_id"), E.name.label("experiment"), A.id.label("arm_id"), A.label.label("arm"),
            A.provider_key.label("provider"), A.model_id.label("model"), AgentConfiguration.architecture,
            T.id.label("task_id"), T.category, T.difficulty, T.split, R.status, R.success, R.quality_score,
            R.grading_confidence, R.latency_ms, R.cost_usd, R.cost_verified, R.input_tokens, R.output_tokens,
            R.retries, R.failure_type, R.repetition, R.cost_basis, R.source_system, R.reported_cost_usd,
            R.finished_at, R.started_at, E.created_at)
    q = (
        select(*cols)
        .join(ExperimentArm, ExperimentArm.id == ExperimentRun.arm_id)
        .join(BenchmarkTask, BenchmarkTask.id == ExperimentRun.task_id)
        .join(Experiment, Experiment.id == ExperimentRun.experiment_id)
        .join(AgentConfiguration, AgentConfiguration.id == ExperimentArm.agent_configuration_id)
        .where(ExperimentRun.data_source == source)
    )
    if f.get("experiment_id"):
        # An experiment asked for by ID is shown even when archived: archiving hides it from lists, not history.
        q = q.where(Experiment.id == int(f["experiment_id"]))
    else:
        q = q.where(Experiment.archived.is_(False))
    if f.get("provider"):
        q = q.where(ExperimentArm.provider_key == f["provider"])
    if f.get("model"):
        q = q.where(ExperimentArm.model_id == f["model"])
    if f.get("architecture"):
        q = q.where(AgentConfiguration.architecture == f["architecture"])
    if f.get("category"):
        q = q.where(BenchmarkTask.category == f["category"])
    if f.get("difficulty"):
        q = q.where(BenchmarkTask.difficulty == f["difficulty"])
    if f.get("status"):
        q = q.where(ExperimentRun.status == f["status"])
    if f.get("date_from"):
        q = q.where(Experiment.created_at >= datetime.fromisoformat(f["date_from"]).replace(tzinfo=UTC))
    if f.get("date_to"):
        q = q.where(Experiment.created_at < datetime.fromisoformat(f["date_to"]).replace(tzinfo=UTC) + timedelta(days=1))
    out = []
    for row in db.execute(q).mappings():
        d = dict(row)
        d["when"] = d.pop("finished_at") or d.pop("started_at", None) or d["created_at"]
        d.pop("started_at", None)
        d.pop("created_at")
        out.append(d)
    return out


def _group_by(runs: list[dict], key) -> dict:
    g: dict = defaultdict(list)
    for r in runs:
        g[key(r)].append(r)
    return g


def _group(runs: list[dict], key: str) -> dict[str, list[dict]]:
    g: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        g[r[key]].append(r)
    return g


def pareto(points: list[dict]) -> list[str]:
    """Labels of points not dominated on (lower cost per success, higher quality)."""
    pts = [p for p in points if p["cost_per_success"] is not None and p["quality"] is not None]
    front = []
    for p in pts:
        dominated = any(
            q is not p and q["cost_per_success"] <= p["cost_per_success"] and q["quality"] >= p["quality"]
            and (q["cost_per_success"] < p["cost_per_success"] or q["quality"] > p["quality"])
            for q in pts
        )
        if not dominated:
            front.append(p["label"])
    return front


def dashboard(db: Session, source: str, f: dict | None = None) -> dict:
    runs = load_runs(db, source, f)
    overall = run_metrics(runs, ci="success")
    exp_ids = {r["experiment_id"] for r in runs}

    # Cost vs quality per arm, and the Pareto frontier.
    arm_points = []
    for arm_id, rs in _group(runs, "arm_id").items():
        m = run_metrics(rs, ci=False)
        arm_points.append({"label": f"{rs[0]['experiment']} · {rs[0]['arm']}", "arm": rs[0]["arm"],
                           "model": rs[0]["model"], "architecture": rs[0]["architecture"],
                           "cost_per_success": m["cost_per_success"], "quality": m["quality"],
                           "success_rate": m["success_rate"], "latency_p50_ms": m["latency_p50_ms"],
                           "runs": m["attempted"]})
    front = set(pareto(arm_points))
    for p in arm_points:
        p["pareto"] = p["label"] in front

    leaderboard = []
    # One row per provider and model: the same model ID at two providers is two different services.
    for _, rs in _group_by(runs, lambda r: (r["provider"], r["model"])).items():
        model = rs[0]["model"]
        m = run_metrics(rs, ci="success")
        leaderboard.append({"model": model, "provider": rs[0]["provider"], **{k: m[k] for k in (
            "success_rate", "success_rate_ci", "quality", "cost_per_success", "latency_p50_ms", "latency_p95_ms",
            "attempted", "insufficient_sample")}})
    leaderboard.sort(key=lambda x: (x["success_rate"] or 0), reverse=True)

    architectures = []
    for arch, rs in _group(runs, "architecture").items():
        m = run_metrics(rs, ci="success")
        architectures.append({"architecture": arch, **{k: m[k] for k in (
            "success_rate", "success_rate_ci", "quality", "cost_per_success", "latency_p50_ms", "attempted",
            "retry_rate")}})
    order = {"single": 0, "two": 1, "four": 2, "eight": 3, "custom": 4}
    architectures.sort(key=lambda x: order.get(x["architecture"], 9))

    # Weekly history.
    weekly: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if r["when"] and r["status"] in ATTEMPTED:
            d = r["when"].date()
            weekly[(d - timedelta(days=d.weekday())).isoformat()].append(r)
    history = []
    for wk in sorted(weekly):
        m = run_metrics(weekly[wk], ci=False)
        history.append({"week": wk, "success_rate": m["success_rate"], "quality": m["quality"],
                        "spend_usd": m["total_cost_usd"], "runs": m["attempted"],
                        "latency_p95_ms": m["latency_p95_ms"]})

    # Monthly spend and a simple linear projection, labeled as a projection.
    monthly: dict[str, float] = defaultdict(float)
    for r in runs:
        if r["when"] and r["cost_usd"]:
            monthly[r["when"].strftime("%Y-%m")] += r["cost_usd"]
    months = sorted(monthly)
    forecast = []
    if len(months) >= 2:
        y = np.array([monthly[m] for m in months])
        slope, intercept = np.polyfit(np.arange(len(y)), y, 1)
        last = datetime.strptime(months[-1], "%Y-%m")
        for i in range(1, 4):
            mo = (last.month - 1 + i) % 12 + 1
            yr = last.year + (last.month - 1 + i) // 12
            forecast.append({"month": f"{yr}-{mo:02d}", "projected_usd": max(0.0, float(intercept + slope * (len(y) - 1 + i)))})

    tokens_by_model = [{"model": rs[0]["model"], "provider": rs[0]["provider"],
                        "input": sum(r["input_tokens"] for r in rs), "output": sum(r["output_tokens"] for r in rs)}
                       for rs in _group_by(runs, lambda r: (r["provider"], r["model"])).values()]

    run_ids = [r["id"] for r in runs if r["status"] in ATTEMPTED]
    agents = []
    if run_ids:
        agg: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "tokens": 0, "latency_ms": 0.0, "steps": 0,
                                                     "failed": 0})
        for chunk in range(0, len(run_ids), 5000):
            for t in db.execute(select(ExecutionTrace.agent_role, ExecutionTrace.cost_usd, ExecutionTrace.input_tokens,
                                       ExecutionTrace.output_tokens, ExecutionTrace.latency_ms, ExecutionTrace.status)
                                .where(ExecutionTrace.run_id.in_(run_ids[chunk:chunk + 5000]))):
                a = agg[t[0]]
                a["cost_usd"] += t[1] or 0.0
                a["tokens"] += (t[2] or 0) + (t[3] or 0)
                a["latency_ms"] += t[4] or 0.0
                a["steps"] += 1
                a["failed"] += t[5] == "failed"
        agents = [{"agent": k, **v} for k, v in sorted(agg.items(), key=lambda kv: -kv[1]["cost_usd"])]

    lat = [r["latency_ms"] / 1000 for r in runs if r["latency_ms"] and r["status"] in ATTEMPTED]
    latency_hist = []
    if lat:
        counts, edges = np.histogram(lat, bins=min(20, max(5, len(lat) // 20)))
        latency_hist = [{"from_s": float(edges[i]), "to_s": float(edges[i + 1]), "count": int(c)}
                        for i, c in enumerate(counts)]

    heat = []
    for model, rs in _group(runs, "model").items():
        for cat, cr in _group(rs, "category").items():
            m = run_metrics(cr)
            heat.append({"model": model, "category": cat, "success_rate": m["success_rate"], "runs": m["attempted"]})

    exps = list(db.execute(select(Experiment).where(Experiment.data_source == source, Experiment.archived.is_(False))
                           .order_by(Experiment.created_at.desc()).limit(8)).scalars())
    recs = list(db.execute(select(OptimizationRecommendation).where(
        OptimizationRecommendation.data_source == source)).scalars())
    baseline_cps = None
    savings = None
    # Arms with no API fee (local models) are left out until Phase 2 models their electricity and hardware.
    pts_with_cost = [p for p in arm_points if p["cost_per_success"]]
    if pts_with_cost:
        # Potential savings: gap between the average arm and the cheapest arm that meets the median quality.
        med_q = float(np.median([p["quality"] for p in pts_with_cost if p["quality"] is not None] or [0]))
        ok = [p for p in pts_with_cost if (p["quality"] or 0) >= med_q]
        baseline_cps = float(np.median([p["cost_per_success"] for p in pts_with_cost]))
        if ok:
            best = min(p["cost_per_success"] for p in ok)
            savings = {"per_success_usd": baseline_cps - best,
                       "pct": (baseline_cps - best) / baseline_cps * 100 if baseline_cps else None,
                       "basis": "Median arm's cost per successful task versus the cheapest arm at or above the "
                                "median quality, among paid arms only. An estimate, not a verified saving."}

    return {
        "source": source,
        "kpis": {**overall, "experiments": len(exp_ids), "tasks_executed": overall["attempted"],
                 "failed_tasks": overall["attempted"] - overall["successes"],
                 "agent_reliability": safe_div(sum(a["steps"] - a["failed"] for a in agents),
                                               sum(a["steps"] for a in agents)) if agents else None,
                 "estimated_savings": savings, "optimization_opportunities": len(recs)},
        "cost_quality": arm_points,
        "leaderboard": leaderboard,
        "architectures": architectures,
        "history": history,
        "monthly_spend": [{"month": m, "spend_usd": monthly[m]} for m in months],
        "forecast": forecast,
        "tokens_by_model": tokens_by_model,
        "failures": [{"type": k, "count": v} for k, v in sorted(overall["failures"].items(), key=lambda kv: -kv[1])],
        "agents": agents,
        "latency_histogram": latency_hist,
        "heatmap": heat,
        "recent_experiments": [{"id": e.id, "name": e.name, "status": e.status, "created_at": e.created_at.isoformat(),
                                "arms": len(e.arms)} for e in exps],
        "recommendations": [{"id": r.id, "title": r.title, "current": r.current_configuration,
                             "recommended": r.recommended_configuration,
                             "expected_cost_reduction_pct": r.expected_cost_reduction_pct,
                             "expected_quality_impact": r.expected_quality_impact,
                             "expected_latency_impact": r.expected_latency_impact, "sample_size": r.sample_size,
                             "uncertainty": r.uncertainty, "risks": r.risks,
                             "validation_experiment": r.validation_experiment} for r in recs],
    }


def comparison(db: Session, exp: Experiment) -> dict:
    runs = load_runs(db, exp.data_source, {"experiment_id": exp.id})
    by_arm = _group(runs, "arm_id")
    arms = []
    baseline = None
    for arm in exp.arms:
        m = run_metrics(by_arm.get(arm.id, []), full_ci=True)
        row = {"arm_id": arm.id, "label": arm.label, "model": arm.model_id, "provider": arm.provider_key,
               "architecture": arm.agent_configuration.architecture, "is_baseline": arm.is_baseline, **m}
        arms.append(row)
        if arm.is_baseline:
            baseline = row
    if baseline:
        for row in arms:
            row["vs_baseline"] = {
                "success_rate": None if row["success_rate"] is None or baseline["success_rate"] is None
                else row["success_rate"] - baseline["success_rate"],
                "cost_per_success_pct": None if not baseline["cost_per_success"] or row["cost_per_success"] is None
                else (row["cost_per_success"] - baseline["cost_per_success"]) / baseline["cost_per_success"] * 100,
                "latency_p50_pct": None if not baseline["latency_p50_ms"] or row["latency_p50_ms"] is None
                else (row["latency_p50_ms"] - baseline["latency_p50_ms"]) / baseline["latency_p50_ms"] * 100,
            }
    base_runs = by_arm.get(baseline["arm_id"], []) if baseline else []
    for row in arms:
        if baseline and not row["is_baseline"]:
            row["tests"] = paired_tests(base_runs, by_arm.get(row["arm_id"], []))
    per_task = defaultdict(dict)
    for r in runs:
        if r["status"] in ATTEMPTED:
            cell = per_task[r["task_id"]].setdefault(r["arm_id"], {"success": 0, "n": 0})
            cell["n"] += 1
            cell["success"] += bool(r["success"])
    return {"arms": arms, "per_task": per_task, "min_tasks_per_arm": MIN_TASKS_PER_ARM,
            "method": "Means with 95% bootstrap confidence intervals (2,000 resamples, percentile method). Each configuration is tested against the baseline on shared "
                      "tasks: a paired permutation test for quality and McNemar's exact test for success, at α = 0.05. "
                      f"Fewer than {MIN_TASKS_PER_ARM} shared tasks is an insufficient sample and is never called "
                      "significant. p-values are not adjusted for multiple comparisons."}
