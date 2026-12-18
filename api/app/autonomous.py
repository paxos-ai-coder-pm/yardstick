"""Autonomous optimization loop (spec feature 10).

1. Establish and measure the baseline configuration on the dev tasks.
2. Find bottlenecks (cost and latency by agent, failure types).
3. Form a hypothesis and change one thing (model, architecture, max tokens or retries).
4. Run a controlled experiment: the current accepted configuration and the candidate, same tasks,
   same settings, randomized order.
5. Accept only if the 95% CI of the target metric's change clears the step target and no mandatory
   constraint is broken. Otherwise reject. Record everything.
6. Repeat until the objective, the spend cap, the iteration cap or the time cap is reached, nothing
   improves, or the user stops it.
7. Validate the final configuration against the original baseline on the holdout split. If it
   fails there, roll back automatically to the baseline.

Every accepted configuration is a numbered version; any can be rolled back to.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .analytics import load_runs, run_metrics
from .db import session_scope
from .experiments.executor import execute_experiment
from .experiments.pricing import LOCAL_PROVIDERS, current_price, experiment_spend
from .product_analytics import change_properties, track
from .models import AgentConfiguration, AuditLog, AutonomousRun, ExecutionTrace, Experiment, ExperimentRun
from .stats import LOWER_IS_BETTER, MIN_PAIRED_TASKS, paired_improvement

log = logging.getLogger("yardstick.autonomous")

METRIC_LABEL = {"cost_per_success": "cost per successful task", "success_rate": "success rate", "quality": "quality",
                "latency_p95": "P95 latency"}


def now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- configuration helpers

def describe(cfg: dict, db: Session) -> str:
    c = db.get(AgentConfiguration, cfg["agent_configuration_id"])
    name = c.name + ("" if c.builtin else f" v{c.version}") if c else f"config {cfg['agent_configuration_id']}"
    p = cfg.get("params", {})
    return f"{name} · {cfg['model_id']} · max tokens {p.get('max_tokens')} · retries {p.get('max_retries')}"


def candidates(run: AutonomousRun, current: dict, tried: set[str], db: Session, bottleneck: dict) -> list[dict]:
    """One-change modifications of the current configuration, most promising first for the goal."""
    metric = run.goal.get("metric", "cost_per_success")
    space = run.search_space or {}
    out: list[dict] = []

    cons = run.constraints or {}

    def add(change: str, hypothesis: str, **patch):
        cfg = {**current, "params": {**current.get("params", {}), **patch.pop("params", {})}, **patch}
        # Don't spend money on a model the constraints rule out anyway.
        if cons.get("local_only") and cfg["provider_key"] not in LOCAL_PROVIDERS:
            return
        if cons.get("preferred_providers") and cfg["provider_key"] not in cons["preferred_providers"]:
            return
        key = sig(cfg)
        if key not in tried and key != sig(current):
            out.append({"config": cfg, "change": change, "hypothesis": hypothesis})

    def price_of(m):
        p = current_price(db, m["provider_key"], m["model_id"])
        return None if p is None else p.input_per_mtok + 3 * p.output_per_mtok

    cur_price = price_of(current)
    cur_cfg = db.get(AgentConfiguration, current["agent_configuration_id"])
    cur_agents = len(cur_cfg.spec.get("roles", [])) if cur_cfg else 1
    top_agent = (bottleneck.get("agents") or [{}])[0]
    models = sorted(space.get("models", []), key=lambda m: (price_of(m) is None, price_of(m) or 0))
    archs = []
    for cid in space.get("agent_configuration_ids", []):
        c = db.get(AgentConfiguration, cid)
        if c:
            archs.append((len(c.spec.get("roles", [])), cid, c.name))
    archs.sort()
    lower_better = LOWER_IS_BETTER[metric]
    if metric in ("cost_per_success", "latency_p95"):
        for n, cid, name in archs:
            if n < cur_agents:
                add(f"architecture → {name}",
                    f"{top_agent.get('agent', 'One agent')} takes {top_agent.get('cost_share', 0):.0%} of cost and "
                    f"{top_agent.get('latency_share', 0):.0%} of time. {name} uses {n} agent{'s' if n != 1 else ''} "
                    f"instead of {cur_agents}, so {METRIC_LABEL[metric]} should fall if success holds.",
                    agent_configuration_id=cid)
        for m in models:
            if cur_price is not None and price_of(m) is not None and price_of(m) < cur_price:
                add(f"model → {m['model_id']}",
                    f"{m['model_id']} is priced lower than {current['model_id']}; if success holds, "
                    f"{METRIC_LABEL[metric]} falls.", provider_key=m["provider_key"], model_id=m["model_id"])
        for mt in sorted(space.get("max_tokens", []), reverse=True):
            if mt < current.get("params", {}).get("max_tokens", 0):
                add(f"max tokens → {mt}", f"Answers rarely need the full output limit; a lower cap of {mt} bounds "
                                          "the cost of long or looping replies.", params={"max_tokens": mt})
        for rt in sorted(space.get("max_retries", [])):
            if rt < current.get("params", {}).get("max_retries", 2):
                add(f"retries → {rt}", f"Fewer retries ({rt}) cut the cost and time spent on calls that fail again.",
                    params={"max_retries": rt})
    else:
        for n, cid, name in reversed(archs):
            if n > cur_agents:
                add(f"architecture → {name}", f"More agents ({n}) add checking, which should raise "
                                              f"{METRIC_LABEL[metric]}.", agent_configuration_id=cid)
        for m in reversed(models):
            if price_of(m) is not None and cur_price is not None and price_of(m) > cur_price:
                add(f"model → {m['model_id']}", f"A stronger, pricier model may raise {METRIC_LABEL[metric]}.",
                    provider_key=m["provider_key"], model_id=m["model_id"])
        for mt in sorted(space.get("max_tokens", [])):
            if mt > current.get("params", {}).get("max_tokens", 0):
                add(f"max tokens → {mt}", "More room to answer should cut truncated replies.", params={"max_tokens": mt})
    _ = lower_better
    return out


def sig(cfg: dict) -> str:
    p = cfg.get("params", {})
    return f"{cfg['agent_configuration_id']}|{cfg['provider_key']}|{cfg['model_id']}|{p.get('max_tokens')}|{p.get('max_retries')}"


def bottlenecks(db: Session, experiment_id: int, arm_id: int | None = None) -> dict:
    """Where cost, time and failures concentrate in an experiment (optionally one arm)."""
    exp = db.get(Experiment, experiment_id)
    source = exp.data_source if exp else "live"  # live, demo or imported: whatever the experiment recorded
    runs = [r for r in load_runs(db, source, {"experiment_id": experiment_id}) if arm_id is None or r["arm_id"] == arm_id]
    ids = [r["id"] for r in runs if r["status"] in ("succeeded", "failed")]
    traces = list(db.execute(select(ExecutionTrace).where(ExecutionTrace.run_id.in_(ids))).scalars()) if ids else []
    cost = sum(t.cost_usd or 0 for t in traces)
    lat = sum(t.latency_ms or 0 for t in traces)
    agents: dict[str, dict] = {}
    stages: dict[int, float] = {}
    for t in traces:
        a = agents.setdefault(t.agent_role, {"agent": t.agent_role, "cost_usd": 0.0, "latency_ms": 0.0, "tokens": 0,
                                             "steps": 0, "failed": 0, "retries": 0})
        a["cost_usd"] += t.cost_usd or 0
        a["latency_ms"] += t.latency_ms or 0
        a["tokens"] += (t.input_tokens or 0) + (t.output_tokens or 0)
        a["steps"] += 1
        a["failed"] += t.status == "failed"
        a["retries"] += max(0, (t.attempts or 1) - 1)
        stages[t.stage_index] = stages.get(t.stage_index, 0) + (t.latency_ms or 0)
    rows = sorted(agents.values(), key=lambda a: -a["cost_usd"])
    for a in rows:
        a["cost_share"] = a["cost_usd"] / cost if cost else 0
        a["latency_share"] = a["latency_ms"] / lat if lat else 0
        a["failure_rate"] = a["failed"] / a["steps"] if a["steps"] else 0
    m = run_metrics(runs)
    findings = []
    if rows:
        top = rows[0]
        if top["cost_share"] >= 0.3:
            findings.append(f"{top['agent']} accounts for {top['cost_share']:.0%} of agent cost.")
        slow = max(rows, key=lambda a: a["latency_share"])
        if slow["latency_share"] >= 0.3:
            findings.append(f"{slow['agent']} accounts for {slow['latency_share']:.0%} of agent time.")
        flaky = [a for a in rows if a["failure_rate"] >= 0.1]
        for a in flaky:
            findings.append(f"{a['agent']} fails on {a['failure_rate']:.0%} of its steps.")
    if stages:
        s = max(stages, key=stages.get)
        findings.append(f"Stage {s + 1} is the slowest, with {stages[s] / max(1, sum(stages.values())):.0%} of step time.")
    if m["failures"]:
        ft, n = max(m["failures"].items(), key=lambda kv: kv[1])
        findings.append(f"The most common failure is {ft.replace('_', ' ')} ({n} run{'s' if n != 1 else ''}).")
    return {"agents": rows, "stages": [{"stage": k + 1, "latency_ms": v} for k, v in sorted(stages.items())],
            "failures": m["failures"], "findings": findings or ["No bottleneck stands out in these runs."],
            "runs": len(ids)}


# ---------------------------------------------------------------- experiment helpers

class _Stop(Exception):
    def __init__(self, reason: str, achieved: bool = False):
        super().__init__(reason)
        self.reason, self.achieved = reason, achieved


def _make_experiment(db: Session, run: AutonomousRun, name: str, arms: list[dict], split: str,
                     task_ids: list[int] | None, max_cost: float) -> Experiment:
    from .routers.experiments import ExperimentBody, create

    s = run.settings
    base_params = arms[0]["params"]
    eb = ExperimentBody(
        name=name, description=f"Created by autonomous run {run.id}: {run.name}", dataset_id=s["dataset_id"],
        hypothesis=arms[-1].get("hypothesis", ""),
        arms=[{"agent_configuration_id": a["agent_configuration_id"], "provider_key": a["provider_key"],
               "model_id": a["model_id"], "is_baseline": i == 0} for i, a in enumerate(arms)],
        task_ids=task_ids, split=split, repetitions=int(s.get("repetitions", 1)), concurrency=int(s.get("concurrency", 4)),
        max_cost_usd=max(0.0, round(max_cost, 4)), randomize=True, use_judge=True, params=base_params,
    )
    exp = create(eb, db)
    e = db.get(Experiment, exp["id"])
    e.config = {**e.config, "autonomous_run_id": run.id}
    # Arms differing only in inference settings need per-arm params; the experiment holds one set, so
    # a params-only change runs each arm in its own experiment.
    return e


def _runs_for(db: Session, exp_id: int, arm_index: int) -> list[dict]:
    e = db.get(Experiment, exp_id)
    arm_id = e.arms[arm_index].id
    return [r for r in load_runs(db, "live", {"experiment_id": exp_id}) if r["arm_id"] == arm_id]


def _child_ids(run: AutonomousRun) -> list[int]:
    """Every experiment this run has launched. Each is recorded before it starts, so this survives restarts."""
    ids: list[int] = []
    for i in run.iterations or []:
        ids += i.get("experiment_ids") or ([i["experiment_id"]] if i.get("experiment_id") else [])
    ids += (run.holdout or {}).get("experiment_ids") or []
    return list(dict.fromkeys(ids))


def _sync_spend(db: Session, run: AutonomousRun) -> float:
    """Spend rebuilt from the budget ledger of every child experiment, so work interrupted by a
    restart is still counted against the limit."""
    run.spent_usd = float(sum(experiment_spend(db, e) for e in _child_ids(run)))
    return run.spent_usd


def _deadline_passed(run: AutonomousRun) -> bool:
    """The time limit runs from the original start (wall clock), so a restart doesn't reset it."""
    started = run.started_at
    if started is None:
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return (now() - started).total_seconds() / 60 >= float(run.settings.get("max_minutes", 60))


def _stop_check(run_id: int) -> str | None:
    with session_scope() as db:
        r = db.get(AutonomousRun, run_id)
        s = r.settings
        _sync_spend(db, r)
        if r.stop_requested:
            return "Stopped by the user."
        if r.spent_usd >= float(s.get("max_spend_usd", 1.0)) - 1e-9:
            return f"Maximum expenditure of ${s.get('max_spend_usd')} reached."
        if _deadline_passed(r):
            return f"Maximum execution time of {s.get('max_minutes')} minutes reached."
    return None


def _cancel_experiment(exp_id: int) -> None:
    with session_scope() as db:
        e = db.get(Experiment, exp_id)
        if e is not None and e.status in ("draft", "queued", "running", "paused"):
            e.status, e.finished_at = "cancelled", e.finished_at or now()
            db.query(ExperimentRun).filter(ExperimentRun.experiment_id == exp_id,
                                           ExperimentRun.status == "pending").update({"status": "cancelled"})


WATCH_INTERVAL_S = 2.0


async def _run_child(run_id: int, exp_id: int) -> None:
    """Run one child experiment, or resume it after a restart. Stop and the time limit are checked
    before it starts and while it runs; either one cancels it and raises _Stop."""
    reason = _stop_check(run_id)
    if reason:
        _cancel_experiment(exp_id)
        raise _Stop(reason)
    with session_scope() as db:
        e = db.get(Experiment, exp_id)
        if e.status == "draft":
            e.status = "queued"
        elif e.status not in ("queued", "running"):
            return  # already finished (or cancelled): nothing to run
    task = asyncio.create_task(execute_experiment(exp_id))
    while True:
        done, _ = await asyncio.wait({task}, timeout=WATCH_INTERVAL_S)
        if done:
            break
        reason = _stop_check(run_id)
        if reason:
            _cancel_experiment(exp_id)  # the executor notices and stops before its next call
            await task
            raise _Stop(reason)
    task.result()


def _incomplete(db: Session, exp_ids: list[int]) -> list[str]:
    out = []
    for x in exp_ids:
        e = db.get(Experiment, x)
        if e is None or e.status != "completed":
            out.append(f"experiment {x} {'is missing' if e is None else 'ended ' + e.status}")
    return out


def _child_estimate(db: Session, run: AutonomousRun, cfgs: list[dict], split: str,
                    task_ids: list[int] | None) -> tuple[float, list[str]]:
    """Cost of the child experiment(s) for these configurations, from the same estimate and start
    rules as any experiment: the actual configurations, the judge they'd get, and every reason the
    normal Start would block (a missing price, a cap). Returns (cost, blocking reasons)."""
    from fastapi import HTTPException

    from .routers.experiments import ExperimentBody, _estimate, _resolve

    s = run.settings
    same = all(c["params"] == cfgs[0]["params"] for c in cfgs)
    groups = [cfgs] if same else [[c] for c in cfgs]
    total, reasons = 0.0, []
    for g in groups:
        body = ExperimentBody(
            name="estimate", dataset_id=s["dataset_id"],
            arms=[{"agent_configuration_id": c["agent_configuration_id"], "provider_key": c["provider_key"],
                   "model_id": c["model_id"], "is_baseline": i == 0} for i, c in enumerate(g)],
            task_ids=task_ids, split=split, repetitions=int(s.get("repetitions", 1)),
            concurrency=int(s.get("concurrency", 4)), use_judge=True, params=g[0]["params"])
        try:
            arms, tasks, judge = _resolve(db, body)
        except HTTPException as e:
            reasons.append(str(e.detail))
            continue
        est = _estimate(db, body, arms, tasks, judge)
        total += est["cost_usd"]
        if est["decision"] == "blocked":
            reasons += est["reasons"]
    return total, list(dict.fromkeys(reasons))


def _providers(db: Session, cfg: dict) -> set[str]:
    """Providers a configuration calls; a routed configuration calls each of its routes' providers."""
    if cfg.get("provider_key") != "routed":
        return {cfg["provider_key"]}
    ac = db.get(AgentConfiguration, cfg["agent_configuration_id"])
    router = ((ac.spec if ac else {}) or {}).get("router") or {}
    return {r["provider_key"] for r in list((router.get("routes") or {}).values()) + [router.get("default") or {}]
            if r.get("provider_key")} or {"routed"}


def _constraints_ok(metrics: dict, constraints: dict, providers: set[str] | None = None,
                    monthly_volume: float | None = None) -> list[str]:
    """Every mandatory constraint that fails, or that can't be checked (which counts as failing)."""
    broken = []
    if constraints.get("min_success_rate") is not None and (metrics["success_rate"] is None or metrics["success_rate"] < constraints["min_success_rate"]):
        broken.append(f"success rate {_p(metrics['success_rate'])} is below {_p(constraints['min_success_rate'])}")
    if constraints.get("min_quality") is not None and (metrics["quality"] is None or metrics["quality"] < constraints["min_quality"]):
        broken.append(f"quality {_p(metrics['quality'])} is below {_p(constraints['min_quality'])}")
    if constraints.get("max_p95_latency_s") is not None and (metrics["latency_p95_ms"] is None or metrics["latency_p95_ms"] / 1000 > constraints["max_p95_latency_s"]):
        broken.append(f"P95 latency {_s(metrics['latency_p95_ms'])} is above {constraints['max_p95_latency_s']} s")
    if constraints.get("max_cost_per_success_usd") is not None and (
            metrics["cost_per_success"] is None or not metrics.get("cost_complete", True)
            or metrics["cost_per_success"] > constraints["max_cost_per_success_usd"]):
        broken.append(f"cost per success ${metrics['cost_per_success'] or 0:.4f} is above "
                      f"${constraints['max_cost_per_success_usd']}" if metrics["cost_per_success"] is not None
                      and metrics.get("cost_complete", True) else "cost per success is unknown")
    if constraints.get("max_execution_time_s") is not None:
        mx = metrics.get("latency_max_ms")
        if mx is None or mx / 1000 > constraints["max_execution_time_s"]:
            broken.append(f"longest run {_s(mx)} is above {constraints['max_execution_time_s']} s")
    if constraints.get("monthly_budget_usd") is not None:
        cpa = metrics.get("cost_per_attempt")
        if monthly_volume is None:
            broken.append("the monthly budget can't be checked without a monthly task volume")
        elif cpa is None or not metrics.get("cost_complete", True):
            broken.append("the monthly budget can't be checked: cost is unknown")
        elif cpa * monthly_volume > constraints["monthly_budget_usd"]:
            broken.append(f"${cpa * monthly_volume:,.2f}/month at {monthly_volume:,.0f} tasks is above "
                          f"${constraints['monthly_budget_usd']:,.2f}")
    if constraints.get("local_only"):
        if providers is None:
            broken.append("local-only can't be checked: the providers are unknown")
        elif providers - set(LOCAL_PROVIDERS):
            broken.append(f"{', '.join(sorted(providers - set(LOCAL_PROVIDERS)))} is a hosted API, not local")
    if constraints.get("preferred_providers"):
        allowed = set(constraints["preferred_providers"])
        if providers is None:
            broken.append("preferred providers can't be checked: the providers are unknown")
        elif providers - allowed:
            broken.append(f"{', '.join(sorted(providers - allowed))} is not a preferred provider")
    return broken


def _p(v):
    return "—" if v is None else f"{v * 100:.1f}%"


def _s(ms):
    return "—" if ms is None else f"{ms / 1000:.1f} s"


def _summary(m: dict) -> dict:
    return {k: m[k] for k in ("attempted", "tasks", "success_rate", "success_rate_ci", "quality", "cost_per_success",
                              "cost_per_attempt", "latency_p50_ms", "latency_p95_ms", "insufficient_sample")}


def _save(run_id: int, **fields) -> None:
    with session_scope() as db:
        r = db.get(AutonomousRun, run_id)
        for k, v in fields.items():
            setattr(r, k, v)


# ---------------------------------------------------------------- the loop

async def execute(run_id: int) -> None:
    with session_scope() as db:
        run = db.get(AutonomousRun, run_id)
        if run.status not in ("queued", "running"):
            return
        run.status, run.started_at = "running", run.started_at or now()
        s = run.settings
        dev_ids = s.get("dev_task_ids") or None
        baseline = {**run.baseline, "params": run.baseline.get("params") or s.get("params", {})}
        goal, constraints = run.goal, run.constraints
        holdout_running = (run.holdout or {}).get("status") == "running"
    metric = goal.get("metric", "cost_per_success")
    target = float(goal.get("target_pct", 30))
    step_target = float(goal.get("step_target_pct", target))
    max_spend = float(s.get("max_spend_usd", 1.0))

    try:
        if holdout_running:
            # Interrupted during holdout validation: finish that, don't start new iterations.
            await _holdout(run_id)
            return
        # 1-2. Baseline. An entry is recorded before the experiment starts, so a restart resumes it.
        with session_scope() as db:
            run = db.get(AutonomousRun, run_id)
            base_entry = next((i for i in run.iterations or [] if i.get("kind") == "baseline"), None)
        if base_entry is None or base_entry.get("status") != "done":
            if base_entry is None:
                reason = _stop_check(run_id)
                if reason:
                    raise _Stop(reason)
                with session_scope() as db:
                    run = db.get(AutonomousRun, run_id)
                    est, blocked = _child_estimate(db, run, [baseline], "dev", dev_ids)
                    if blocked:
                        raise _Stop("The baseline can't start: " + " ".join(blocked))
                    if run.spent_usd + est > max_spend:
                        raise _Stop(f"The baseline alone is estimated at ${est:.2f}, over the ${max_spend} spend limit.")
                    e = _make_experiment(db, run, f"[auto {run.id}] baseline", [baseline], "dev", dev_ids,
                                         max_spend - run.spent_usd)
                    eid = e.id
                    run.iterations = [*(run.iterations or []), {
                        "n": 0, "kind": "baseline", "status": "running", "experiment_id": eid, "config": baseline,
                        "at": now().isoformat()}]
            else:
                eid = base_entry["experiment_id"]
            await _run_child(run_id, eid)
            with session_scope() as db:
                bad = _incomplete(db, [eid])
                if bad:
                    raise _Stop(f"The baseline didn't complete ({bad[0]}), so there is nothing to compare against.")
                m = run_metrics(_runs_for(db, eid, 0), full_ci=True)
                bn = bottlenecks(db, eid)
                run = db.get(AutonomousRun, run_id)
                _sync_spend(db, run)
                run.versions = [{"version": 1, "config": baseline, "label": describe(baseline, db),
                                 "accepted_at": now().isoformat(), "iteration": 0, "experiment_id": eid,
                                 "metrics": _summary(m), "source": "baseline"}]
                run.current_version = 1
                run.iterations = [
                    {"n": 0, "kind": "baseline", "status": "done", "experiment_id": eid, "config": baseline,
                     "label": describe(baseline, db), "metrics": _summary(m), "bottlenecks": bn,
                     "spent_usd": experiment_spend(db, eid),
                     "constraints_broken": _constraints_ok(m, constraints, _providers(db, baseline)),
                     "at": now().isoformat()},
                    *[i for i in run.iterations if i.get("kind") != "baseline"]]

        while True:
            with session_scope() as db:
                run = db.get(AutonomousRun, run_id)
                last = (run.iterations or [None])[-1]
                resume = last if last and last.get("kind") == "candidate" and last.get("status") == "running" else None
            if resume is None:
                reason = _stop_check(run_id)
                if reason:
                    raise _Stop(reason)
                with session_scope() as db:
                    run = db.get(AutonomousRun, run_id)
                    its = [i for i in run.iterations if i.get("kind") == "candidate"]
                    if len(its) >= int(s.get("max_iterations", 4)):
                        raise _Stop(f"Maximum of {s.get('max_iterations', 4)} iterations reached.")
                    current = next(v for v in run.versions if v["version"] == run.current_version)
                    tried = {sig(i["config"]) for i in its} | {sig(v["config"]) for v in run.versions}
                    bn = next((i["bottlenecks"] for i in reversed(run.iterations) if i.get("bottlenecks")), {})
                    options = candidates(run, current["config"], tried, db, bn)
                    if not options:
                        raise _Stop("No meaningful improvement left to try in the search space.")
                    cand = options[0]
                    cost_est, blocked = _child_estimate(db, run, [current["config"], cand["config"]], "dev", dev_ids)
                    if blocked:
                        raise _Stop(f"The next experiment ({cand['change']}) can't start: " + " ".join(blocked))
                    remaining = max_spend - run.spent_usd
                    if cost_est > remaining:
                        raise _Stop(f"Maximum expenditure: the next controlled experiment is estimated at "
                                    f"${cost_est:.2f}, more than the ${remaining:.2f} left of the ${max_spend} limit.")
                    n = len(its) + 1
                    if current["config"]["params"] == cand["config"]["params"]:
                        e = _make_experiment(db, run, f"[auto {run.id}] iteration {n}: {cand['change']}",
                                             [current["config"], {**cand["config"], "hypothesis": cand["hypothesis"]}],
                                             "dev", dev_ids, remaining)
                        pair, ids_now = [[e.id, 0], [e.id, 1]], [e.id]
                    else:
                        # Inference settings are per experiment, so run the two arms as twin experiments on the same tasks.
                        e1 = _make_experiment(db, run, f"[auto {run.id}] iteration {n}: control", [current["config"]],
                                              "dev", dev_ids, remaining / 2)
                        e2 = _make_experiment(db, run, f"[auto {run.id}] iteration {n}: {cand['change']}",
                                              [{**cand["config"], "hypothesis": cand["hypothesis"]}], "dev", dev_ids,
                                              remaining / 2)
                        pair, ids_now = [[e1.id, 0], [e2.id, 0]], [e1.id, e2.id]
                    resume = {"n": n, "kind": "candidate", "status": "running", "hypothesis": cand["hypothesis"],
                              "change": cand["change"], "config": cand["config"], "experiment_id": ids_now[-1],
                              "experiment_ids": ids_now, "pair": pair, "estimate_usd": cost_est,
                              "at": now().isoformat()}
                    # Recorded in the same transaction that creates the experiments, before any of them runs.
                    run.iterations = [*run.iterations, resume]
            entry = resume
            for x in entry["experiment_ids"]:
                await _run_child(run_id, x)
            achieved = _judge_iteration(run_id, entry, metric, step_target, target, constraints)
            if achieved:
                raise _Stop(achieved, achieved=True)
            with session_scope() as db:
                run = db.get(AutonomousRun, run_id)
                no_gain = 0
                for i in reversed([i for i in run.iterations if i.get("kind") == "candidate"]):
                    if i.get("status") == "accepted":
                        break
                    no_gain += 1
            if no_gain >= int(s.get("patience", 2)):
                raise _Stop(f"No meaningful improvement in the last {no_gain} attempts.")
    except _Stop as st:
        await _finish(run_id, st.reason, st.achieved)
    except Exception as e:  # noqa: BLE001
        log.exception("autonomous run %s failed", run_id)
        _save(run_id, status="failed", stop_reason=f"{type(e).__name__}: {e}"[:2000], finished_at=now())


def _judge_iteration(run_id: int, entry: dict, metric: str, step_target: float, target: float,
                     constraints: dict) -> str | None:
    """Accept or reject one finished candidate. Returns the stop reason if the overall objective is met."""
    pair = [tuple(p) for p in (entry.get("pair") or [])]
    with session_scope() as db:
        bad = _incomplete(db, entry["experiment_ids"])
        base_runs = _runs_for(db, *pair[0]) if pair and not bad else []
        cand_runs = _runs_for(db, *pair[1]) if pair and not bad else []
        imp = paired_improvement(base_runs, cand_runs, metric)
        cm = run_metrics(cand_runs, full_ci=True)
        bm = run_metrics(base_runs, full_ci=True)
        broken = _constraints_ok(cm, constraints, _providers(db, entry["config"]))
        spent = sum(experiment_spend(db, x) for x in entry["experiment_ids"])
        if bad:
            accepted, why = False, ("Rejected: the controlled experiment didn't complete (" + "; ".join(bad)
                                    + "), so its results can't be compared.")
        elif imp["tasks"] < MIN_PAIRED_TASKS:
            accepted, why = False, (f"Rejected: only {imp['tasks']} shared tasks, fewer than {MIN_PAIRED_TASKS}, "
                                    "so the result can't be trusted.")
        elif imp["ci"] is None:
            accepted, why = False, "Rejected: the target metric couldn't be measured for both configurations."
        elif imp["ci"][0] < step_target:
            accepted, why = False, (f"Rejected: the 95% CI for the change in {METRIC_LABEL[metric]} is "
                                    f"{imp['ci'][0]:+.1f}% to {imp['ci'][1]:+.1f}%, which doesn't clear the "
                                    f"{step_target:+.0f}% target.")
        elif broken:
            accepted, why = False, "Rejected: " + "; ".join(broken) + "."
        else:
            accepted, why = True, (f"Accepted: the 95% CI for the change in {METRIC_LABEL[metric]} is "
                                   f"{imp['ci'][0]:+.1f}% to {imp['ci'][1]:+.1f}%, clearing the {step_target:+.0f}% "
                                   "target, and every constraint holds.")
        run = db.get(AutonomousRun, run_id)
        _sync_spend(db, run)
        bn = None
        if accepted:
            bn = bottlenecks(db, pair[1][0], db.get(Experiment, pair[1][0]).arms[pair[1][1]].id)
        its = list(run.iterations)
        idx = next(k for k in range(len(its) - 1, -1, -1) if its[k].get("kind") == "candidate"
                   and its[k].get("n") == entry["n"])
        its[idx] = {**its[idx], "status": "accepted" if accepted else "rejected", "decision_reason": why,
                    "improvement": imp, "candidate_metrics": _summary(cm), "control_metrics": _summary(bm),
                    "constraints_broken": broken, "spent_usd": spent, "label": describe(entry["config"], db),
                    "bottlenecks": bn, "finished_at": now().isoformat()}
        run.iterations = its
        if accepted:
            v = len(run.versions) + 1
            run.versions = [*run.versions, {"version": v, "config": entry["config"],
                                            "label": describe(entry["config"], db), "accepted_at": now().isoformat(),
                                            "iteration": entry["n"], "experiment_id": pair[1][0],
                                            "arm_index": pair[1][1], "metrics": _summary(cm),
                                            "source": entry["change"]}]
            run.current_version = v
        # Objective: the current configuration against the original baseline, on the same dev tasks.
        base_iter = next(i for i in run.iterations if i.get("kind") == "baseline")
        orig = _runs_for(db, base_iter["experiment_id"], 0)
        best = next(v for v in run.versions if v["version"] == run.current_version)
        best_runs = _runs_for(db, best["experiment_id"], best.get("arm_index", 0))
        overall = paired_improvement(orig, best_runs, metric) if run.current_version > 1 else None
        run.goal = {**run.goal, "progress": overall}
        best_broken = _constraints_ok(run_metrics(best_runs), constraints, _providers(db, best["config"]))
    if overall and overall["ci"] and overall["ci"][0] >= target and not best_broken:
        return (f"Objective achieved: {METRIC_LABEL[metric]} improved by {overall['improvement_pct']:.1f}% "
                f"(95% CI {overall['ci'][0]:.1f}% to {overall['ci'][1]:.1f}%) against the baseline, "
                f"clearing the {target:.0f}% target.")
    return None


async def _finish(run_id: int, reason: str, achieved: bool) -> None:
    """Holdout validation of the final configuration, with automatic rollback if it fails there."""
    with session_scope() as db:
        run = db.get(AutonomousRun, run_id)
        run.stop_reason = reason
        user_stop = run.stop_requested
        _sync_spend(db, run)
        final = next((v for v in run.versions if v["version"] == run.current_version), None)
        baseline_v = next((v for v in run.versions if v["version"] == 1), None)
        skip = None
        left = float(run.settings.get("max_spend_usd", 1.0)) - run.spent_usd
        if final is None:
            skip = "There is no measured baseline to validate."
        elif run.current_version == 1:
            skip = "No change was accepted, so the baseline stays and there is nothing to validate."
        elif user_stop:
            skip = "Stopped by the user before holdout validation."
        elif _deadline_passed(run):
            skip = "The time limit was reached before holdout validation."
        else:
            est, blocked = _child_estimate(db, run, [baseline_v["config"], final["config"]], "holdout", None)
            if blocked:
                skip = "Holdout validation can't start: " + " ".join(blocked)
            elif est > left:
                skip = f"Holdout validation is estimated at ${est:.2f}, more than the ${left:.2f} left of the limit."
        if skip:
            run.holdout = {"status": "skipped", "reason": skip}
            run.status = "stopped" if user_stop else "completed"
            run.finished_at = now()
            db.add(AuditLog(action="autonomous.finish", entity="autonomous_run", entity_id=run.id,
                            details={"reason": run.stop_reason, "holdout": "skipped", "spent": run.spent_usd}))
            track(db, "autonomous_finished", autonomous_run_id=run.id, kept=False, holdout="skipped",
                  metric=run.goal.get("metric", "cost_per_success"), spent_usd=run.spent_usd)
            return
        if baseline_v["config"]["params"] == final["config"]["params"]:
            e = _make_experiment(db, run, f"[auto {run.id}] holdout validation", [baseline_v["config"], final["config"]],
                                 "holdout", None, left)
            pair, ids = [[e.id, 0], [e.id, 1]], [e.id]
        else:
            e1 = _make_experiment(db, run, f"[auto {run.id}] holdout: baseline", [baseline_v["config"]], "holdout", None,
                                  left / 2)
            e2 = _make_experiment(db, run, f"[auto {run.id}] holdout: final", [final["config"]], "holdout", None, left / 2)
            pair, ids = [[e1.id, 0], [e2.id, 0]], [e1.id, e2.id]
        run.holdout = {"status": "running", "experiment_ids": ids, "pair": pair}
    await _holdout(run_id)


async def _holdout(run_id: int) -> None:
    """Run (or resume) the recorded holdout experiments and decide whether the final configuration holds."""
    with session_scope() as db:
        run = db.get(AutonomousRun, run_id)
        ids = list(run.holdout["experiment_ids"])
        pair = [tuple(p) for p in run.holdout["pair"]]
    try:
        for x in ids:
            await _run_child(run_id, x)
    except _Stop as st:
        with session_scope() as db:
            run = db.get(AutonomousRun, run_id)
            _sync_spend(db, run)
            run.holdout = {**run.holdout, "status": "skipped", "reason": f"Holdout validation stopped: {st.reason}"}
            run.status = "stopped" if run.stop_requested else "completed"
            run.finished_at = now()
            track(db, "autonomous_finished", autonomous_run_id=run.id, kept=False, holdout="skipped",
                  metric=run.goal.get("metric", "cost_per_success"), spent_usd=run.spent_usd)
        return
    with session_scope() as db:
        run = db.get(AutonomousRun, run_id)
        metric = run.goal.get("metric", "cost_per_success")
        bad = _incomplete(db, ids)
        b = _runs_for(db, *pair[0]) if not bad else []
        f = _runs_for(db, *pair[1]) if not bad else []
        imp = paired_improvement(b, f, metric)
        fm = run_metrics(f, full_ci=True)
        final = next((v for v in run.versions if v["version"] == run.current_version), None)
        broken = _constraints_ok(fm, run.constraints, _providers(db, final["config"]) if final else None)
        if bad:
            broken = [f"holdout experiment didn't complete ({'; '.join(bad)})", *broken]
        spent = sum(experiment_spend(db, x) for x in ids)
        _sync_spend(db, run)
        passed = not broken and imp["improvement_pct"] is not None and imp["improvement_pct"] > 0
        verdict = {"status": "passed" if passed else "failed", "experiment_ids": ids, "pair": [list(p) for p in pair],
                   "improvement": imp, "final_metrics": _summary(fm),
                   "baseline_metrics": _summary(run_metrics(b, full_ci=True)),
                   "constraints_broken": broken, "spent_usd": spent,
                   "note": (f"Holdout has {imp['tasks']} tasks, fewer than {MIN_PAIRED_TASKS}: the check is indicative, "
                            "not a significance test.") if imp["insufficient_sample"] else ""}
        if not passed:
            prev = run.current_version
            run.current_version = 1
            verdict["rolled_back"] = {"from_version": prev, "to_version": 1,
                                      "reason": "; ".join(broken) if broken else "the improvement didn't hold on the holdout tasks"}
            run.iterations = [*run.iterations, {"kind": "rollback", "status": "done", "from_version": prev, "to_version": 1,
                                                "automatic": True, "reason": verdict["rolled_back"]["reason"],
                                                "at": now().isoformat()}]
        run.holdout = verdict
        run.status = "completed"
        run.finished_at = now()
        db.add(AuditLog(action="autonomous.finish", entity="autonomous_run", entity_id=run.id,
                        details={"reason": run.stop_reason, "holdout": verdict["status"], "spent": run.spent_usd}))
        kept = passed and run.current_version != 1
        track(db, "autonomous_finished", autonomous_run_id=run.id, kept=kept, holdout=verdict["status"],
              metric=metric, spent_usd=run.spent_usd,
              **(change_properties(run_metrics(b), fm, imp if metric == "cost_per_success" else None) if kept else {}))


def _one_change_configs(run: AutonomousRun, base: dict) -> list[dict]:
    """Every configuration one change away from the baseline in the search space."""
    space = run.search_space or {}
    out = []
    for m in space.get("models", []):
        out.append({**base, "provider_key": m["provider_key"], "model_id": m["model_id"]})
    for cid in space.get("agent_configuration_ids", []):
        out.append({**base, "agent_configuration_id": cid})
    for mt in space.get("max_tokens", []):
        out.append({**base, "params": {**base["params"], "max_tokens": mt}})
    for rt in space.get("max_retries", []):
        out.append({**base, "params": {**base["params"], "max_retries": rt}})
    return out


def plan_estimate(db: Session, run: AutonomousRun) -> dict:
    """Upper bound before starting, from the standard estimate (actual configurations and the judge
    they'd get): baseline + each iteration (the control plus the dearest candidate in the search
    space) + holdout (baseline plus the dearest candidate). "blocked" lists what would stop the
    baseline from starting, such as a missing price."""
    s = run.settings
    dev_ids = s.get("dev_task_ids") or None
    base = {**run.baseline, "params": run.baseline.get("params") or s.get("params", {})}
    b, blocked = _child_estimate(db, run, [base], "dev", dev_ids)
    hold_b, _ = _child_estimate(db, run, [base], "holdout", None)
    dearest_dev, dearest_hold, notes = b, hold_b, []
    for c in _one_change_configs(run, base):
        dev, why = _child_estimate(db, run, [c], "dev", dev_ids)
        hold, _ = _child_estimate(db, run, [c], "holdout", None)
        dearest_dev, dearest_hold = max(dearest_dev, dev), max(dearest_hold, hold)
        if why:
            notes.append(f"{describe(c, db)}: {' '.join(why)}")
    per_iter = b + dearest_dev
    hold = hold_b + dearest_hold
    total = b + int(s.get("max_iterations", 4)) * per_iter + hold
    return {"baseline_usd": round(b, 4), "per_iteration_usd": round(per_iter, 4), "holdout_usd": round(hold, 4),
            "worst_case_usd": round(total, 4), "max_spend_usd": s.get("max_spend_usd"),
            "decision": "blocked" if blocked else "ok", "blocked": blocked, "candidate_notes": notes,
            "note": "Each iteration is estimated as the current configuration plus the dearest candidate in the "
                    "search space, including the judge. The spend limit is enforced before and during every "
                    "experiment, so the run stops instead of exceeding it."}


def rollback(db: Session, run: AutonomousRun, version: int) -> None:
    if not any(v["version"] == version for v in run.versions):
        raise ValueError(f"No version {version}")
    prev = run.current_version
    run.current_version = version
    run.iterations = [*run.iterations, {"kind": "rollback", "status": "done", "from_version": prev, "to_version": version,
                                        "automatic": False, "reason": "Rolled back by the user.", "at": now().isoformat()}]
    db.add(AuditLog(action="autonomous.rollback", entity="autonomous_run", entity_id=run.id,
                    details={"from": prev, "to": version}))


