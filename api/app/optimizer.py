"""Optimization engine: finds the most efficient configuration for a workload under business
constraints, and turns measured evidence into recommendations.

Rules from the spec:
- Never fabricate results. Every recommendation starts from measured runs; anything projected
  is kept in `predicted`, apart from `evidence`.
- Flag insufficient samples (fewer than 10 shared tasks).
- Check every mandatory constraint; if nothing satisfies them, explain the limiting factors.

A "configuration" is an agent architecture (configuration id, so a specific version) plus a
provider and model. Its metrics pool every graded run of that configuration in the chosen
experiments. Comparisons between two configurations use only the tasks both ran.
"""

from __future__ import annotations

import uuid
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .agents.routing import build_routed_spec, is_routed
from .analytics import load_runs, pareto, run_metrics
from .experiments.pricing import LOCAL_PROVIDERS
from .models import AgentConfiguration, ExecutionTrace, Experiment, ExperimentArm, OptimizationRecommendation
from .stats import MIN_PAIRED_TASKS, paired_improvement, paired_tests

OBJECTIVES = {
    # weights for (cost, quality, latency, success); higher weight = matters more
    "balanced": (0.25, 0.25, 0.25, 0.25),
    "min_cost": (0.7, 0.1, 0.1, 0.1),
    "max_quality": (0.1, 0.7, 0.1, 0.1),
    "min_latency": (0.1, 0.1, 0.7, 0.1),
    "max_success": (0.1, 0.1, 0.1, 0.7),
}

CONSTRAINT_LABELS = {
    "min_quality": "Minimum quality score", "min_success_rate": "Minimum success rate",
    "max_cost_per_success_usd": "Maximum cost per successful task", "max_execution_time_s": "Maximum execution time",
    "max_p95_latency_s": "Maximum P95 latency", "monthly_budget_usd": "Monthly expenditure limit",
    "preferred_providers": "Preferred providers", "local_only": "Local-only execution",
}


def _key(r: dict) -> tuple:
    return (r["agent_configuration_id"], r["provider"], r["model"])


def _label(cfg: AgentConfiguration, provider: str, model: str) -> str:
    version = "" if cfg.builtin else f" v{cfg.version}"
    return f"{cfg.name}{version} · {model}" if not is_routed(cfg.spec) else f"{cfg.name}{version} (routed)"


def gather(db: Session, source: str, experiment_ids: list[int] | None) -> dict[tuple, dict]:
    """Every configuration with graded runs, with its runs and pooled metrics."""
    # Holdout tasks are kept for validation. Results on them (earlier validations) must not feed the
    # choice of what to validate next, or the holdout stops being unseen.
    runs = [r for r in load_runs(db, source) if r.get("split") != "holdout"]
    if experiment_ids:
        runs = [r for r in runs if r["experiment_id"] in set(experiment_ids)]
    arm_cfg = dict(db.execute(select(ExperimentArm.id, ExperimentArm.agent_configuration_id)).all())
    for r in runs:
        r["agent_configuration_id"] = arm_cfg.get(r["arm_id"])
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in runs:
        if r["status"] in ("succeeded", "failed"):
            groups[_key(r)].append(r)
    out = {}
    for key, rs in groups.items():
        cfg = db.get(AgentConfiguration, key[0])
        if cfg is None or cfg.architecture in ("lolo", "9to5"):
            continue
        m = run_metrics(rs, full_ci=True)
        lat = [r["latency_ms"] for r in rs if r["latency_ms"] is not None]
        out[key] = {
            "key": f"{key[0]}|{key[1]}|{key[2]}", "agent_configuration_id": key[0], "provider_key": key[1],
            "model_id": key[2], "label": _label(cfg, key[1], key[2]), "architecture": cfg.architecture,
            "agents": len(cfg.spec.get("roles", [])), "local": key[1] in LOCAL_PROVIDERS,
            "experiments": sorted({r["experiment_id"] for r in rs}), "runs": rs, "metrics": m,
            "max_latency_ms": max(lat) if lat else None, "spec": cfg.spec, "config_name": cfg.name,
        }
    return out


def check(c: dict, constraints: dict, volume: float) -> list[dict]:
    """Each mandatory constraint against a candidate. Status: meets (the 95% CI clears the
    limit), likely (only the point estimate does), fails, or unknown (not measurable)."""
    m = c["metrics"]
    rows = []

    def minimum(name, value, ci, limit, fmt):
        if value is None:
            status = "unknown"
        elif value < limit:
            status = "fails"
        elif ci and ci[0] >= limit:
            status = "meets"
        else:
            status = "likely"
        rows.append({"constraint": name, "label": CONSTRAINT_LABELS[name], "limit": limit, "value": value, "ci": ci,
                     "status": status, "detail": f"{fmt(value)} vs at least {fmt(limit)}"})

    def maximum(name, value, ci, limit, fmt):
        if value is None:
            status = "unknown"
        elif value > limit:
            status = "fails"
        elif ci is None or ci[1] <= limit:
            status = "meets" if ci else "likely"
        else:
            status = "likely"
        rows.append({"constraint": name, "label": CONSTRAINT_LABELS[name], "limit": limit, "value": value, "ci": ci,
                     "status": status, "detail": f"{fmt(value)} vs at most {fmt(limit)}"})

    pct = lambda v: "—" if v is None else f"{v * 100:.1f}%"  # noqa: E731
    usd = lambda v: "—" if v is None else f"${v:,.4f}"  # noqa: E731
    sec = lambda v: "—" if v is None else f"{v:.1f} s"  # noqa: E731
    if constraints.get("min_quality") is not None:
        minimum("min_quality", m["quality"], m["quality_ci"], constraints["min_quality"], pct)
    if constraints.get("min_success_rate") is not None:
        minimum("min_success_rate", m["success_rate"], m["success_rate_ci"], constraints["min_success_rate"], pct)
    if constraints.get("max_cost_per_success_usd") is not None:
        maximum("max_cost_per_success_usd", m["cost_per_success"] if m["cost_complete"] else None,
                m.get("cost_per_success_ci"), constraints["max_cost_per_success_usd"], usd)
    if constraints.get("max_p95_latency_s") is not None:
        maximum("max_p95_latency_s", None if m["latency_p95_ms"] is None else m["latency_p95_ms"] / 1000, None,
                constraints["max_p95_latency_s"], sec)
    if constraints.get("max_execution_time_s") is not None:
        maximum("max_execution_time_s", None if c["max_latency_ms"] is None else c["max_latency_ms"] / 1000, None,
                constraints["max_execution_time_s"], sec)
    if constraints.get("monthly_budget_usd") is not None:
        monthly = None if m["cost_per_attempt"] is None or not m["cost_complete"] else m["cost_per_attempt"] * volume
        maximum("monthly_budget_usd", monthly, None, constraints["monthly_budget_usd"],
                lambda v: "—" if v is None else f"${v:,.2f}/month at {volume:,.0f} tasks")
    if constraints.get("preferred_providers"):
        ok = c["provider_key"] in constraints["preferred_providers"]
        rows.append({"constraint": "preferred_providers", "label": CONSTRAINT_LABELS["preferred_providers"],
                     "limit": constraints["preferred_providers"], "value": c["provider_key"], "ci": None,
                     "status": "meets" if ok else "fails",
                     "detail": f"{c['provider_key']} {'is' if ok else 'is not'} a preferred provider"})
    if constraints.get("local_only"):
        rows.append({"constraint": "local_only", "label": CONSTRAINT_LABELS["local_only"], "limit": True,
                     "value": c["local"], "ci": None, "status": "meets" if c["local"] else "fails",
                     "detail": "runs locally" if c["local"] else f"{c['provider_key']} is a hosted API"})
    return rows


def _score(cands: list[dict], objective: str) -> None:
    """Weighted score in [0, 1] among candidates, each objective min-max normalized."""
    w = OBJECTIVES.get(objective, OBJECTIVES["balanced"])
    cols = [("cost", lambda c: c["metrics"]["cost_per_success"], True),
            ("quality", lambda c: c["metrics"]["quality"], False),
            ("latency", lambda c: c["metrics"]["latency_p95_ms"], True),
            ("success", lambda c: c["metrics"]["success_rate"], False)]
    for c in cands:
        c["score"] = 0.0
        c["score_parts"] = {}
    for (name, get, lower), weight in zip(cols, w):
        vals = [get(c) for c in cands if get(c) is not None]
        if not vals:
            continue
        lo, hi = min(vals), max(vals)
        for c in cands:
            v = get(c)
            if v is None:
                part = 0.0
            elif hi == lo:
                part = 1.0
            else:
                part = (hi - v) / (hi - lo) if lower else (v - lo) / (hi - lo)
            c["score_parts"][name] = part
            c["score"] += weight * part


def _limiting(cands: list[dict], constraints: dict) -> list[str]:
    out = []
    for name in CONSTRAINT_LABELS:
        if constraints.get(name) in (None, False, []):
            continue
        failing = [c for c in cands if any(x["constraint"] == name and x["status"] in ("fails", "unknown")
                                           for x in c["checks"])]
        if not failing:
            continue
        vals = [x["value"] for c in cands for x in c["checks"] if x["constraint"] == name and x["value"] is not None
                and not isinstance(x["value"], (bool, str, list))]
        best = None if not vals else (max(vals) if name.startswith("min") else min(vals))
        best_txt = "" if best is None else (f"; the best measured is {best * 100:.1f}%" if name in ("min_quality", "min_success_rate")
                                            else f"; the best measured is {best:,.4f}")
        out.append(f"{CONSTRAINT_LABELS[name]}: {len(failing)} of {len(cands)} configurations fail or can't be "
                   f"measured{best_txt}.")
    return out


def _public(c: dict) -> dict:
    m = c["metrics"]
    return {k: c[k] for k in ("key", "agent_configuration_id", "provider_key", "model_id", "label", "architecture",
                              "agents", "local", "experiments", "checks", "feasible", "score", "score_parts", "pareto",
                              "max_latency_ms")} | {
        "metrics": {k: m[k] for k in ("attempted", "tasks", "success_rate", "success_rate_ci", "quality", "quality_ci",
                                      "cost_per_success", "cost_per_success_ci", "cost_per_attempt", "cost_complete",
                                      "latency_p50_ms", "latency_p95_ms", "retry_rate", "failures", "insufficient_sample",
                                      "input_tokens", "output_tokens")}}


# ---------------------------------------------------------------- recommendation strategies

def _compare(cur: dict, cand: dict) -> dict:
    """Measured differences on shared tasks. When the two configurations ran in the same
    experiments, only those controlled comparisons are used (same tasks, settings and time);
    otherwise their pooled runs are paired by task."""
    shared_exps = set(cur["experiments"]) & set(cand["experiments"])
    a = [r for r in cur["runs"] if r["experiment_id"] in shared_exps] if shared_exps else cur["runs"]
    b = [r for r in cand["runs"] if r["experiment_id"] in shared_exps] if shared_exps else cand["runs"]
    cost = paired_improvement(a, b, "cost_per_success")
    lat = paired_improvement(a, b, "latency_p50")
    tests = paired_tests(a, b)
    return {"cost": cost, "latency": lat, "tests": tests, "shared_tasks": cost["tasks"],
            "controlled": bool(shared_exps), "shared_experiments": sorted(shared_exps)}


def _fmt_ci(ci, unit="%"):
    return "no interval" if not ci else f"95% CI {ci[0]:+.1f}{unit} to {ci[1]:+.1f}{unit}"


def _rec(strategy: str, title: str, cur: dict, rec_label: str, evidence: dict, predicted: dict, cost_pct, quality, latency,
         sample: int, uncertainty: str, risks: str, validation: str, checks: list | None = None, action: dict | None = None) -> dict:
    return {"strategy": strategy, "title": title, "current_configuration": cur["label"],
            "recommended_configuration": rec_label, "evidence": evidence, "predicted": predicted,
            "expected_cost_reduction_pct": cost_pct, "expected_quality_impact": quality,
            "expected_latency_impact": latency, "sample_size": sample, "uncertainty": uncertainty, "risks": risks,
            "validation_experiment": validation, "constraints_check": {"rows": checks or [],
                                                                     "all_met": all(x["status"] in ("meets", "likely") for x in (checks or []))},
            "action": action or {}}


def _switch_rec(strategy: str, title: str, cur: dict, cand: dict, why: str) -> dict:
    cmpd = _compare(cur, cand)
    cost, lat, t = cmpd["cost"], cmpd["latency"], cmpd["tests"]
    sv = t["success"]
    small = cmpd["shared_tasks"] < MIN_PAIRED_TASKS
    q_text = ("not measured on shared tasks" if sv["pairs"] == 0 else
              f"{(sv['diff'] or 0) * 100:+.1f} points success on {sv['tasks']} shared tasks "
              f"(McNemar's exact test p = {sv['p_value']:.3f}, {sv['verdict']})")
    l_text = "not measured" if lat["improvement_pct"] is None else (
        f"{-lat['improvement_pct']:+.1f}% median latency ({_fmt_ci(tuple(-x for x in lat['ci'][::-1]) if lat['ci'] else None)})")
    unc = (f"Cost change {_fmt_ci(cost['ci'])} on {cost['tasks']} shared tasks."
           + (f" Fewer than {MIN_PAIRED_TASKS} shared tasks: insufficient sample, treat as indicative." if small else ""))
    risks = []
    if sv["pairs"] and (sv["diff"] or 0) < 0:
        risks.append("Success was lower on shared tasks; watch failure rates after switching.")
    if cand["metrics"]["insufficient_sample"]:
        risks.append("The recommended configuration has fewer than 10 measured tasks.")
    if cand["agents"] < cur["agents"]:
        risks.append("Fewer agents means fewer independent checks on each answer.")
    return _rec(
        strategy, title, cur, cand["label"],
        evidence={"why": why, "shared_tasks": cmpd["shared_tasks"], "experiments": sorted(set(cur["experiments"]) | set(cand["experiments"])),
                  "current": {"cost_per_success": cost["baseline"], "success_rate": cur["metrics"]["success_rate"],
                              "success_rate_ci": cur["metrics"]["success_rate_ci"], "runs": cur["metrics"]["attempted"]},
                  "recommended": {"cost_per_success": cost["candidate"], "success_rate": cand["metrics"]["success_rate"],
                                  "success_rate_ci": cand["metrics"]["success_rate_ci"], "runs": cand["metrics"]["attempted"]},
                  "cost_change": cost, "latency_change": lat, "tests": t},
        predicted={"note": "Assumes production tasks resemble the benchmark tasks these runs measured.",
                   "cost_reduction_pct": cost["improvement_pct"]},
        cost_pct=cost["improvement_pct"], quality=q_text, latency=l_text, sample=cmpd["shared_tasks"], uncertainty=unc,
        risks=" ".join(risks) or "None found in the measured runs.",
        validation=f"Run {cand['label']} against {cur['label']} on the holdout split, 3 repetitions.",
        checks=cand["checks"],
        action={"type": "validate", "candidate": {"agent_configuration_id": cand["agent_configuration_id"],
                                                  "provider_key": cand["provider_key"], "model_id": cand["model_id"]},
                "current": {"agent_configuration_id": cur["agent_configuration_id"], "provider_key": cur["provider_key"],
                            "model_id": cur["model_id"]}},
    )


def _routing(db: Session, cands: list[dict], cur: dict, constraints: dict, best_single: dict | None,
             volume: float = 10_000) -> tuple[dict | None, str]:
    """Route each task difficulty to the cheapest configuration that meets the success floor there.
    `cands` must already meet every constraint; the blended route mix is checked again as a whole."""
    if not cands:
        return None, "No configuration meets every constraint, so there is nothing safe to route to."
    floor = constraints.get("min_success_rate") or 0.0
    groups: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for c in cands:
        for r in c["runs"]:
            groups[r["difficulty"]][c["key"]].append(r)
    total_tasks = len({r["task_id"] for c in cands for r in c["runs"]})
    plan = {}
    for diff, per in groups.items():
        options = []
        for key, rs in per.items():
            m = run_metrics(rs)
            if m["success_rate"] is None or m["cost_per_success"] is None or not m["cost_complete"]:
                continue
            if m["success_rate"] >= floor:
                options.append((m["cost_per_success"], key, m))
        if not options:
            return None, f"No configuration meets the success floor on {diff} tasks."
        cost, key, m = min(options, key=lambda x: x[0])
        plan[diff] = {"key": key, "metrics": m, "tasks": m["tasks"]}
    chosen = {p["key"] for p in plan.values()}
    if len(chosen) < 2:
        return None, "The same configuration is cheapest at every difficulty, so routing adds nothing."
    # Predicted blended cost per success: each difficulty's measured unit cost, weighted by its share of tasks.
    shares = {d: len({r["task_id"] for c in cands for r in c["runs"] if r["difficulty"] == d}) / max(1, total_tasks) for d in plan}
    spend = sum(shares[d] * plan[d]["metrics"]["cost_per_attempt"] for d in plan)
    wins = sum(shares[d] * plan[d]["metrics"]["success_rate"] for d in plan)
    blended_cps = spend / wins if wins else None
    ref = best_single or cur
    ref_cps = ref["metrics"]["cost_per_success"]
    if blended_cps is None or ref_cps is None or blended_cps >= ref_cps:
        return None, "Routing by difficulty would not beat the best single configuration on cost per success."
    by_key = {c["key"]: c for c in cands}
    routes = {}
    for d, p in plan.items():
        c = by_key[p["key"]]
        routes[d] = {"label": c["label"], "agent_configuration_id": c["agent_configuration_id"],
                     "provider_key": c["provider_key"], "model_id": c["model_id"], "spec": c["spec"],
                     "evidence": {"tasks": p["tasks"], "success_rate": p["metrics"]["success_rate"],
                                  "cost_per_success": p["metrics"]["cost_per_success"]}}
    # Recheck every constraint against the route mix: the runs each route would take, together.
    mixed = [r for d, p in plan.items() for r in by_key[p["key"]]["runs"] if r["difficulty"] == d]
    lat = [r["latency_ms"] for r in mixed if r["latency_ms"] is not None]
    mix = {"metrics": run_metrics(mixed, full_ci=True), "max_latency_ms": max(lat) if lat else None,
           "provider_key": None, "local": None}
    per_provider = {k: v for k, v in constraints.items() if k not in ("local_only", "preferred_providers")}
    checks = check(mix, per_provider, volume)
    providers = {by_key[p["key"]]["provider_key"] for p in plan.values()}
    if constraints.get("preferred_providers"):
        ok = providers <= set(constraints["preferred_providers"])
        checks.append({"constraint": "preferred_providers", "label": CONSTRAINT_LABELS["preferred_providers"],
                       "limit": constraints["preferred_providers"], "value": sorted(providers), "ci": None,
                       "status": "meets" if ok else "fails", "detail": "routes use " + ", ".join(sorted(providers))})
    if constraints.get("local_only"):
        ok = providers <= set(LOCAL_PROVIDERS)
        checks.append({"constraint": "local_only", "label": CONSTRAINT_LABELS["local_only"], "limit": True,
                       "value": ok, "ci": None, "status": "meets" if ok else "fails",
                       "detail": "every route runs locally" if ok else "a route uses a hosted API"})
    failing = [x["label"] for x in checks if x["status"] not in ("meets", "likely")]
    if failing:
        return None, "The route mix doesn't meet: " + ", ".join(failing) + "."
    small = [d for d, p in plan.items() if p["tasks"] < 3]
    cut = (ref_cps - blended_cps) / ref_cps * 100
    rec = _rec(
        "routing", "Route tasks to a configuration by difficulty", cur,
        "Routed: " + "; ".join(f"{d} → {r['label']}" for d, r in sorted(routes.items())),
        evidence={"why": "Measured per-difficulty results show different configurations are cheapest at different "
                         "difficulties while meeting the success floor.",
                  "per_difficulty": {d: r["evidence"] | {"configuration": r["label"]} for d, r in routes.items()},
                  "compared_with": ref["label"], "compared_cost_per_success": ref_cps},
        predicted={"note": "Blended from each difficulty's measured cost and success, weighted by that difficulty's "
                           "share of benchmark tasks. Not measured as a whole; validate it.",
                   "blended_cost_per_success": blended_cps, "task_shares": shares, "cost_reduction_pct": cut},
        cost_pct=cut, quality="Each difficulty keeps a configuration that met the success floor there (predicted).",
        latency="Mixed: depends on which route each task takes (not measured as a whole).",
        sample=total_tasks,
        uncertainty="Predicted, not measured. " + (f"Difficulties with fewer than 3 tasks: {', '.join(small)}." if small else
                                                   "Per-difficulty samples are small; validate before adopting."),
        risks="Misjudged task difficulty sends hard tasks to the cheaper configuration.",
        validation="Create the routed configuration and run it against the current configuration on the holdout split.",
        checks=checks,
        action={"type": "routing", "by": "difficulty",
                "routes": {d: {k: v for k, v in r.items() if k != "evidence"} for d, r in routes.items()},
                "default": {k: v for k, v in routes[max(routes, key=lambda d: ["beginner", "intermediate", "advanced", "expert"].index(d) if d in ["beginner", "intermediate", "advanced", "expert"] else 0)].items() if k != "evidence"},
                "current": {"agent_configuration_id": cur["agent_configuration_id"], "provider_key": cur["provider_key"],
                            "model_id": cur["model_id"]}},
    )
    return rec, ""


def _retry_policy(db: Session, cur: dict) -> tuple[dict | None, str]:
    ids = [r["id"] for r in cur["runs"]]
    traces = list(db.execute(select(ExecutionTrace).where(ExecutionTrace.run_id.in_(ids))).scalars()) if ids else []
    retried = [t for t in traces if (t.attempts or 1) > 1 and t.attempt_log]
    if len(retried) < 5:
        return None, f"Only {len(retried)} agent steps were retried; too few to judge the retry policy."
    rescued = sum(1 for t in retried if t.status == "completed")
    retry_cost = sum(a.get("cost_usd") or 0 for t in retried for a in t.attempt_log if (a.get("attempt") or 1) > 1)
    total = sum(r["cost_usd"] or 0 for r in cur["runs"])
    rate = rescued / len(retried)
    if rate >= 0.3:
        return None, f"Retries rescued {rate:.0%} of retried steps, so they earn their cost."
    share = retry_cost / total * 100 if total else None
    return _rec(
        "retry_policy", "Lower the retry limit", cur, f"{cur['label']} with at most 1 retry",
        evidence={"why": "Most retried agent steps still failed.", "retried_steps": len(retried), "rescued": rescued,
                  "rescue_rate": rate, "retry_cost_usd": retry_cost, "total_cost_usd": total},
        predicted={"note": "Assumes later retries would fail as often as the measured ones.", "cost_reduction_pct": share},
        cost_pct=share, quality=f"Retries rescued {rescued} of {len(retried)} steps; at most that many could be lost.",
        latency="Lower: fewer backoff waits.", sample=len(retried),
        uncertainty="Based on retried steps only; no interval.", risks="Transient provider errors may fail more runs.",
        validation="Re-run the same tasks with max retries 1 and compare failure rates."), ""


def _human_review(cur: dict) -> tuple[dict | None, str]:
    m = cur["metrics"]
    if m["success_rate"] is None or m["success_rate"] < 0.8 or m["attempted"] < 10:
        return None, "Needs a configuration with at least 80% success over 10+ runs."
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in cur["runs"]:
        by_cat[r["category"]].append(r)
    overall_fail = 1 - m["success_rate"]
    fails = sum(1 for r in cur["runs"] if not r["success"])
    if not fails:
        return None, "No failures to target."
    risky = [c for c, rs in by_cat.items() if (1 - np.mean([1.0 if r["success"] else 0.0 for r in rs])) >= max(2 * overall_fail, 0.15)]
    if not risky:
        return None, "Failures are spread across categories, so targeted review wouldn't help."
    covered = sum(1 for c in risky for r in by_cat[c] if not r["success"])
    share = sum(len(by_cat[c]) for c in risky) / m["attempted"]
    return _rec(
        "human_review", "Review only the categories that fail most", cur,
        f"{cur['label']} with human review of {', '.join(risky)} outputs only",
        evidence={"why": "Failures concentrate in a few task categories.", "categories": {
            c: {"runs": len(by_cat[c]), "failure_rate": 1 - float(np.mean([1.0 if r["success"] else 0.0 for r in by_cat[c]]))}
            for c in by_cat}, "overall_failure_rate": overall_fail},
        predicted={"note": "Applies the measured category mix to production.", "share_reviewed": share,
                   "failures_caught_share": covered / fails},
        cost_pct=None, quality=f"Catches {covered} of {fails} measured failures while reviewing {share:.0%} of outputs (predicted).",
        latency="Unchanged for automated work; reviewed outputs wait for a person.", sample=m["attempted"],
        uncertainty="Category samples are small; confirm the pattern on more runs.",
        risks="Failures in unreviewed categories go unnoticed.",
        validation="Track failure rates per category for a month with the targeted review in place."), ""


def _context(db: Session, cur: dict) -> tuple[dict | None, str]:
    if cur["agents"] < 2:
        return None, "A single agent passes no context between agents."
    ids = [r["id"] for r in cur["runs"]]
    traces = list(db.execute(select(ExecutionTrace).where(ExecutionTrace.run_id.in_(ids))).scalars()) if ids else []
    by_run: dict[int, dict[str, ExecutionTrace]] = defaultdict(dict)
    for t in traces:
        by_run[t.run_id][t.agent_role] = t
    comm = sum((s[d].output_tokens or 0) for s in by_run.values() for t in s.values() for d in (t.depends_on or []) if d in s)
    total_in = sum(t.input_tokens or 0 for t in traces)
    share = comm / total_in if total_in else 0
    if share < 0.4:
        return None, f"Agent-to-agent messages are {share:.0%} of input tokens; not enough to target."
    return _rec(
        "context", "Pass summaries between agents instead of full outputs", cur,
        f"{cur['label']} with upstream outputs summarized before they're passed on",
        evidence={"why": "Most input tokens are earlier agents' outputs re-sent downstream.",
                  "communication_tokens": comm, "input_tokens": total_in, "share": share},
        predicted={"note": "Assumes summaries halve the re-sent tokens (an assumption, not measured).",
                   "input_token_reduction_pct": share * 50},
        cost_pct=None, quality="Unknown: summaries can drop details downstream agents need.",
        latency="Slightly lower: shorter prompts.", sample=len(by_run),
        uncertainty="The 50% compression is an assumption.", risks="Lost details can cause agent communication failures.",
        validation="Edit the workflow in Agent Studio so agents read summaries, then compare on the same tasks."), ""


def _token_limits(cur: dict) -> tuple[dict | None, str]:
    trunc = [r for r in cur["runs"] if r["failure_type"] == "incomplete_task"]
    if len(trunc) < 2:
        return None, "No pattern of answers cut off at the token limit."
    return _rec(
        "token_limits", "Raise the output token limit", cur, f"{cur['label']} with a higher max tokens per call",
        evidence={"why": "Runs failed because an agent hit its output limit.", "incomplete_runs": len(trunc),
                  "runs": len(cur["runs"])},
        predicted={"note": "Those runs may succeed with more room; cost per call rises slightly."},
        cost_pct=None, quality=f"Up to {len(trunc)} more successes (predicted).", latency="Slightly higher.",
        sample=len(cur["runs"]), uncertainty="Depends on whether the answers fit in the new limit.",
        risks="Higher worst-case cost per call.", validation="Replay the truncated runs with a higher limit."), ""


def analyze(db: Session, source: str = "live", constraints: dict | None = None, objective: str = "balanced",
            experiment_ids: list[int] | None = None, current: dict | None = None, monthly_volume: float = 10_000,
            save: bool = True) -> dict:
    constraints = {k: v for k, v in (constraints or {}).items() if v not in (None, "", [])}
    groups = gather(db, source, experiment_ids)
    cands = list(groups.values())
    if not cands:
        return {"empty": True, "message": "No graded runs to analyze yet."}
    for c in cands:
        c["checks"] = check(c, constraints, monthly_volume)
        c["feasible"] = all(x["status"] in ("meets", "likely") for x in c["checks"])
    _score(cands, objective)
    pts = [{"label": c["key"], "cost_per_success": c["metrics"]["cost_per_success"], "quality": c["metrics"]["quality"]}
           for c in cands]
    front = set(pareto(pts))
    for c in cands:
        c["pareto"] = c["key"] in front
    feasible = sorted([c for c in cands if c["feasible"]], key=lambda c: (c["metrics"]["insufficient_sample"], -c["score"]))
    best = feasible[0] if feasible else None

    if current:
        cur = groups.get((current.get("agent_configuration_id"), current.get("provider_key"), current.get("model_id")))
    else:
        # Default: the most-run configuration, which is usually what's in use.
        cur = max(cands, key=lambda c: c["metrics"]["attempted"])
    if cur is None:
        cur = max(cands, key=lambda c: c["metrics"]["attempted"])

    recs: list[dict] = []
    strategies: list[dict] = []

    def note(name: str, fired: bool, why: str = ""):
        strategies.append({"strategy": name, "fired": fired, "reason": why})

    def rank(cs):  # measured on enough tasks first, then by objective score
        return sorted(cs, key=lambda c: (c["metrics"]["insufficient_sample"], -c["score"]))

    cheaper_model = [c for c in feasible if c is not cur and c["agent_configuration_id"] == cur["agent_configuration_id"]
                     and c["model_id"] != cur["model_id"] and _cheaper(c, cur)]
    cheaper_model = rank(cheaper_model)
    if cheaper_model:
        recs.append(_switch_rec("replace_model", "Use a cheaper model for the same workflow", cur, cheaper_model[0],
                                "Same architecture, a different model, measured cheaper per successful task while "
                                "meeting the constraints."))
        note("Replace expensive models with cheaper alternatives", True)
    else:
        note("Replace expensive models with cheaper alternatives", False,
             "No measured configuration with the same architecture and a cheaper model meets the constraints.")
    fewer = [c for c in feasible if c is not cur and c["model_id"] == cur["model_id"] and c["agents"] < cur["agents"]
             and _cheaper(c, cur)]
    fewer = rank(fewer)
    if fewer:
        recs.append(_switch_rec("reduce_agents", "Use fewer agents", cur, fewer[0],
                                f"{fewer[0]['agents']} agents instead of {cur['agents']} on the same model, measured "
                                "cheaper per successful task while meeting the constraints."))
        note("Reduce unnecessary agents", True)
    else:
        note("Reduce unnecessary agents", False, "No measured configuration with fewer agents on the same model is "
                                                 "cheaper and meets the constraints.")
    if best is not None and best is not cur and all(r["recommended_configuration"] != best["label"] for r in recs):
        broken = [x["label"] for x in check(cur, constraints, monthly_volume) if x["status"] in ("fails", "unknown")]
        why = "Highest weighted score among configurations that meet every constraint."
        if broken:
            why = f"The current configuration doesn't meet: {', '.join(broken)}. " + why
        recs.append(_switch_rec("best_feasible", f"Best configuration for the '{objective}' objective"
                                + (" (current breaks a constraint)" if broken else ""), cur, best, why))
    routing, why = _routing(db, feasible, cur, constraints, best, monthly_volume)
    if routing:
        recs.append(routing)
    note("Route simple tasks to smaller models and complex tasks to advanced models", bool(routing), why)
    for name, fn in (("Optimize retry policies", lambda: _retry_policy(db, cur)),
                     ("Introduce conditional human review", lambda: _human_review(cur)),
                     ("Reduce redundant context", lambda: _context(db, cur)),
                     ("Optimize token consumption", lambda: _token_limits(cur))):
        r, w = fn()
        if r:
            recs.append(r)
        note(name, bool(r), w)
    note("Execute independent agents in parallel", False,
         "Already done: agents whose inputs are ready run in parallel in every built-in and custom workflow.")
    note("Optimize agent responsibilities", False,
         "Needs a human decision about roles; the workflow editor in Agent Studio is where to change them.")

    analysis_id = uuid.uuid4().hex[:12]
    evidence_ds = {d for (d,) in db.execute(select(Experiment.dataset_id).where(
        Experiment.id.in_(cur["experiments"] or [-1]))).all()}
    for r in recs:
        if r.get("action") and len(evidence_ds) == 1:
            r["action"]["dataset_id"] = next(iter(evidence_ds))
    if save:
        db.query(OptimizationRecommendation).filter(OptimizationRecommendation.data_source == source,
                                                    OptimizationRecommendation.status == "open").delete()
        for r in recs:
            db.add(OptimizationRecommendation(
                title=r["title"], current_configuration=r["current_configuration"],
                recommended_configuration=r["recommended_configuration"], evidence=_json(r["evidence"]),
                expected_cost_reduction_pct=r["expected_cost_reduction_pct"],
                expected_quality_impact=r["expected_quality_impact"][:200], expected_latency_impact=r["expected_latency_impact"][:200],
                sample_size=r["sample_size"], uncertainty=r["uncertainty"][:300], risks=r["risks"],
                validation_experiment=r["validation_experiment"], data_source=source, strategy=r["strategy"],
                predicted=_json(r["predicted"] | {"action": r["action"]}),
                constraints_check=_json(r["constraints_check"] | {"limits": constraints, "objective": objective,
                                                                  "monthly_volume": monthly_volume}),
                status="open", analysis_id=analysis_id))
        db.flush()
    return {
        "analysis_id": analysis_id, "source": source, "objective": objective, "constraints": constraints,
        "monthly_volume": monthly_volume, "current": _public(cur), "best": _public(best) if best else None,
        "candidates": sorted((_public(c) for c in cands), key=lambda c: (-int(c["feasible"]), -c["score"])),
        "feasible_count": len(feasible), "limiting_factors": [] if feasible else _limiting(cands, constraints),
        "recommendations": recs, "strategies": strategies,
        "method": "Constraints are checked against 95% bootstrap confidence intervals: 'meets' when the interval "
                  "clears the limit, 'likely' when only the point estimate does. The objective score min-max "
                  "normalizes cost per success, quality, P95 latency and success rate across configurations and "
                  "weights them. The Pareto frontier is on cost per success and quality. Comparisons between two "
                  "configurations use only tasks both ran.",
    }


def _cheaper(a: dict, b: dict) -> bool:
    ca, cb = a["metrics"]["cost_per_success"], b["metrics"]["cost_per_success"]
    return ca is not None and cb is not None and ca < cb


def _json(v):
    """Round-trip through JSON-safe types (tuples to lists, numpy floats to float)."""
    import json

    return json.loads(json.dumps(v, default=lambda o: float(o) if hasattr(o, "__float__") else str(o)))


def create_routed_config(db: Session, action: dict, name: str = "Routed by difficulty") -> AgentConfiguration:
    from sqlalchemy import func

    spec = build_routed_spec(action["by"], action["routes"], action["default"])
    version = (db.execute(select(func.max(AgentConfiguration.version)).where(AgentConfiguration.name == name)).scalar_one() or 0) + 1
    cfg = AgentConfiguration(name=name, architecture="routed", version=version, spec=spec, builtin=False)
    db.add(cfg)
    db.flush()
    return cfg
