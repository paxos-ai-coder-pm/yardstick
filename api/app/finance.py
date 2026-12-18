"""Financial model: operating cost, savings, ROI, payback, break-even and TCO.

Inputs come in two kinds, and every number in the output says which it rests on:
- measured: from a live experiment's runs (success rate, tokens, API and judge cost);
- assumptions: user-editable, each shown with its default and description.

Outputs are labeled "measured", "estimated" (measured unit costs × assumptions at the
chosen volume) or "projected" (over time or at other volumes).

Integrity rules from the spec:
- Missing prices are never zero. An unpriced configuration makes its costs "not defined".
- Zero denominators return None plus the reason.
- No double counting: hardware is a one-time investment and is not also depreciated into
  monthly operating cost; retries, failed runs and agent-to-agent messages are already
  inside the measured API cost and are shown only as "of which" breakdowns.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .analytics import load_runs
from .experiments.pricing import LOCAL_PROVIDERS, current_price
from .models import BudgetLedger, ExecutionTrace, Experiment, ExperimentArm
from .stats import bootstrap_ci

# key: (label, default, unit, description, min, max, step)
ASSUMPTIONS: dict[str, tuple] = {
    "monthly_volume": ("Monthly task volume", 10_000, "tasks/month", "Tasks the configuration would handle each month.",
                       100, 1_000_000, 100),
    "price_multiplier": ("Model pricing", 1.0, "× current price",
                         "Scales the measured API cost. 0.5 models DeepSeek's off-peak rate.", 0.1, 3.0, 0.05),
    "input_tokens_per_task": ("Input tokens per task", None, "tokens",
                              "Blank uses the measured average for each configuration.", 0, 200_000, 100),
    "output_tokens_per_task": ("Output tokens per task", None, "tokens",
                               "Blank uses the measured average for each configuration.", 0, 100_000, 50),
    "agents": ("Number of agents", None, "agents",
               "Blank uses the configuration's own count. Changing it scales tokens per task proportionally.", 1, 16, 1),
    "success_rate": ("Success rate", None, "0–1",
                     "Blank uses the measured success rate of the candidate configuration.", 0, 1, 0.01),
    "human_hourly_cost": ("Human labor cost", 50.0, "$/hour", "Fully loaded hourly cost of the people involved.",
                          0, 500, 1),
    "manual_minutes_per_task": ("Manual time per task", 15.0, "minutes",
                                "Time for a person to do the task without AI. Used when the baseline is the manual process.",
                                0, 480, 1),
    "review_share": ("Share of outputs reviewed", 0.2, "0–1", "Fraction of AI outputs a person checks.", 0, 1, 0.05),
    "review_minutes_per_task": ("Review time per checked output", 2.0, "minutes", "Time a person spends checking one output.",
                                0, 120, 0.5),
    "rework_minutes_per_failure": ("Time to handle a failed task", 15.0, "minutes",
                                   "Time a person spends fixing or redoing a task the AI failed.", 0, 480, 1),
    "eval_share": ("Share of production tasks evaluated", 0.05, "0–1",
                   "Fraction of tasks graded in production by the judge, at the measured judge cost.", 0, 1, 0.01),
    "hardware_cost": ("Hardware cost", 0.0, "$ one-time",
                      "Upfront hardware, such as a GPU machine for local models. Counted once, as investment.",
                      0, 200_000, 100),
    "electricity_per_kwh": ("Electricity cost", 0.15, "$/kWh", "Applies to local-model configurations only.", 0, 1, 0.01),
    "gpu_power_watts": ("GPU power draw", 300.0, "watts", "Average draw of the machine while running local models.",
                        0, 3000, 10),
    "gpu_utilization": ("GPU utilization", 0.6, "0–1",
                        "Share of powered-on time the GPU is busy. Lower means more powered hours per task.", 0.05, 1, 0.05),
    "infrastructure_monthly": ("Infrastructure expenditure", 0.0, "$/month",
                               "Cloud, hosting and monitoring for the candidate configuration.", 0, 100_000, 10),
    "implementation_cost": ("Implementation investment", 5_000.0, "$ one-time",
                            "Engineering and rollout cost to adopt the candidate.", 0, 1_000_000, 100),
    "horizon_months": ("Analysis horizon", 36, "months", "Period for ROI and total cost of ownership.", 1, 120, 1),
}

SCALE_POINTS = [1_000, 10_000, 100_000, 1_000_000]
MC_DRAWS = 5_000


def defaults() -> dict:
    return {k: v[1] for k, v in ASSUMPTIONS.items()}


def assumption_list(values: dict) -> list[dict]:
    out = []
    d = defaults()
    for k, (lbl, default, unit, desc, lo, hi, step) in ASSUMPTIONS.items():
        out.append({"key": k, "label": lbl, "value": values.get(k), "default": default, "unit": unit,
                    "description": desc, "min": lo, "max": hi, "step": step,
                    "source": "measured" if values.get(k) is None and default is None
                    else ("default" if values.get(k) == d[k] else "user")})
    return out


@dataclass
class ArmMeasure:
    arm_id: int | None
    label: str
    provider: str
    model: str
    architecture: str
    agents: int
    local: bool
    attempts: int
    successes: int
    success_rate: float | None
    success_rate_ci: tuple[float, float] | None
    cost_per_attempt: float | None  # API fee only, retries included
    costs: list[float]  # per attempt, for resampling
    input_tokens: float
    output_tokens: float
    cached_tokens: float
    reasoning_tokens: float
    latency_s: float | None
    judge_cost_per_attempt: float
    in_price: float | None
    out_price: float | None
    price_verified: bool
    breakdown: dict
    # Average cost of one judge call. Production evaluation cost is this times the share of tasks graded.
    judge_cost_per_call: float = 0.0


def _measure(db: Session, exp: Experiment, arm: ExperimentArm) -> ArmMeasure:
    runs = [r for r in load_runs(db, exp.data_source, {"experiment_id": exp.id}) if r["arm_id"] == arm.id
            and r["status"] in ("succeeded", "failed")]
    headline = [r for r in runs if r["grading_confidence"] not in ("judge_low_confidence", "self_judged", "grading_failed")]
    succ = [1.0 if r["success"] else 0.0 for r in headline]
    n = len(runs)
    costs = [r["cost_usd"] for r in runs]
    priced = n > 0 and all(c is not None for c in costs)
    spec = (arm.config_snapshot or {}).get("spec") or {}
    price = current_price(db, arm.provider_key, arm.model_id)
    run_ids = [r["id"] for r in runs]

    judge = 0.0
    judge_calls = 0
    if run_ids:
        judge, judge_calls = db.execute(select(func.coalesce(func.sum(BudgetLedger.amount_usd), 0.0), func.count()).where(
            BudgetLedger.source == "judge", BudgetLedger.run_id.in_(run_ids))).one()
        judge, judge_calls = float(judge), int(judge_calls)

    # "Of which" components, from per-agent traces. Subsets of the API cost, never added to it.
    traces = list(db.execute(select(ExecutionTrace).where(ExecutionTrace.run_id.in_(run_ids))).scalars()) if run_ids else []
    cached = sum(t.cached_input_tokens or 0 for t in traces)
    reasoning = sum(t.reasoning_tokens or 0 for t in traces)
    retry_cost = 0.0
    retry_known = True
    by_run: dict[int, dict[str, ExecutionTrace]] = defaultdict(dict)
    for t in traces:
        by_run[t.run_id][t.agent_role] = t
        if (t.attempts or 1) > 1:
            if t.attempt_log:
                retry_cost += sum(a.get("cost_usd") or 0 for a in t.attempt_log if (a.get("attempt") or 1) > 1)
            else:
                retry_known = False
    comm_tokens = 0
    for steps in by_run.values():
        for t in steps.values():
            for dep in t.depends_on or []:
                if dep in steps:
                    comm_tokens += steps[dep].output_tokens or 0
    failed_cost = sum(r["cost_usd"] or 0 for r in runs if not r["success"])
    in_price = price.input_per_mtok if price else None
    comp = {
        "input_tokens": sum(r["input_tokens"] for r in runs),
        "output_tokens": sum(r["output_tokens"] for r in runs),
        "cached_tokens": cached,
        "reasoning_tokens": reasoning,
        "api_requests": sum(t.attempts or 0 for t in traces),
        "failed_cost": failed_cost if priced else None,
        "retry_cost": retry_cost if (priced and retry_known) else None,
        "communication_tokens": comm_tokens,
        "communication_cost": comm_tokens * in_price / 1e6 if in_price is not None else None,
        "judge_cost": judge,
        "total_api_cost": sum(costs) if priced else None,
    }
    lat = [r["latency_ms"] / 1000 for r in runs if r["latency_ms"]]
    return ArmMeasure(
        arm.id, arm.label, arm.provider_key, arm.model_id, arm.agent_configuration.architecture,
        len(spec.get("roles", [])) or 1, arm.provider_key in LOCAL_PROVIDERS, n, int(sum(succ)),
        float(np.mean(succ)) if succ else None, bootstrap_ci(succ),
        (sum(costs) / n) if priced else None, [c for c in costs if c is not None],
        comp["input_tokens"] / n if n else 0.0, comp["output_tokens"] / n if n else 0.0,
        cached / n if n else 0.0, reasoning / n if n else 0.0, float(np.median(lat)) if lat else None,
        judge / n if n else 0.0, in_price, price.output_per_mtok if price else None,
        bool(price and price.verified), comp,
        # Per call, not per attempt: regrades add calls as well as cost, and attempts that weren't judged
        # don't dilute it. eval_share is then applied once.
        judge / judge_calls if judge_calls else 0.0,
    )


def _unit_cost(m: ArmMeasure, a: dict, override: bool) -> tuple[float | None, dict]:
    """Variable cost per task and its parts. override=True applies the token/agent/success
    assumptions (candidate only)."""
    tin, tout = m.input_tokens, m.output_tokens
    if override:
        if a.get("input_tokens_per_task") is not None:
            tin = float(a["input_tokens_per_task"])
        if a.get("output_tokens_per_task") is not None:
            tout = float(a["output_tokens_per_task"])
        if a.get("agents"):
            scale = float(a["agents"]) / max(1, m.agents)
            tin, tout = tin * scale, tout * scale
    sr = m.success_rate
    if override and a.get("success_rate") is not None:
        sr = float(a["success_rate"])
    if not override and a.get("_baseline_success_rate") is not None:  # scenarios only
        sr = float(a["_baseline_success_rate"])
    if m.cost_per_attempt is None:
        api = None
    elif m.local:
        api = 0.0
    elif tin == m.input_tokens and tout == m.output_tokens:
        api = m.cost_per_attempt * a["price_multiplier"]  # measured, includes retries and cached-token discounts
    elif m.in_price is not None and m.out_price is not None:
        api = (tin * m.in_price + tout * m.out_price) / 1e6 * a["price_multiplier"]
    elif m.input_tokens + m.output_tokens > 0:
        # No per-token price on file (simulated models): scale the measured cost by the token change.
        api = m.cost_per_attempt * (tin + tout) / (m.input_tokens + m.output_tokens) * a["price_multiplier"]
    else:
        api = None
    hourly = a["human_hourly_cost"] / 60
    parts = {
        "api": api,
        "evaluation": m.judge_cost_per_call * a["eval_share"],
        "human_review": a["review_share"] * a["review_minutes_per_task"] * hourly,
        "failure_handling": None if sr is None else (1 - sr) * a["rework_minutes_per_failure"] * hourly,
        "electricity": 0.0,
    }
    if m.local and m.latency_s:
        hours = m.latency_s / 3600 / max(a["gpu_utilization"], 0.01)
        parts["electricity"] = hours * a["gpu_power_watts"] / 1000 * a["electricity_per_kwh"]
    total = None if any(v is None for v in parts.values()) else sum(parts.values())
    return total, {**parts, "success_rate": sr, "input_tokens": tin, "output_tokens": tout}


def _manual_unit(a: dict) -> float:
    return a["manual_minutes_per_task"] / 60 * a["human_hourly_cost"]


def _div(a, b, reason: str):
    if a is None or b is None:
        return None, "An input is not defined (often an unpriced model)."
    if b == 0:
        return None, reason
    return a / b, None


def compute(base: ArmMeasure | None, cand: ArmMeasure, a: dict) -> dict:
    """One evaluation of the model. base=None means the baseline is the manual process."""
    v = float(a["monthly_volume"])
    cand_unit, cand_parts = _unit_cost(cand, a, override=True)
    if base is None:
        base_unit, base_parts = _manual_unit(a), {"manual_labor": _manual_unit(a)}
    else:
        base_unit, base_parts = _unit_cost(base, a, override=False)
    cand_fixed = a["infrastructure_monthly"]
    base_fixed = 0.0
    investment = a["implementation_cost"] + a["hardware_cost"]
    h = float(a["horizon_months"])

    def monthly(unit, fixed):
        return None if unit is None else unit * v + fixed

    m_base, m_cand = monthly(base_unit, base_fixed), monthly(cand_unit, cand_fixed)
    savings = None if m_base is None or m_cand is None else m_base - m_cand
    reasons = {}
    payback, reasons["payback_months"] = (None, "The candidate costs more each month, so it never pays back.") \
        if savings is not None and savings <= 0 else _div(investment, savings, "No monthly savings.")
    if investment == 0 and savings is not None and savings > 0:
        payback, reasons["payback_months"] = 0.0, None
    benefits = None if savings is None else savings * h
    roi, reasons["roi_pct"] = _div(None if benefits is None else (benefits - investment) * 100, investment,
                                   "Not defined: total investment is $0.")
    reduction, reasons["cost_reduction_pct"] = _div(None if savings is None else savings * 100, m_base,
                                                    "Not defined: the baseline costs $0 a month.")
    unit_gap = None if base_unit is None or cand_unit is None else base_unit - cand_unit
    if unit_gap is None:
        breakeven, reasons["break_even_volume"] = None, "An input is not defined (often an unpriced model)."
    elif unit_gap <= 0:
        breakeven, reasons["break_even_volume"] = None, ("The candidate costs at least as much per task, so "
                                                         "no volume breaks even.")
    else:
        breakeven, reasons["break_even_volume"] = (investment / h + cand_fixed - base_fixed) / unit_gap, None
    sr = cand_parts["success_rate"]
    cps, reasons["cost_per_success"] = _div(cand_parts["api"], sr, "Not defined: the success rate is 0.")
    return {
        "monthly_opex_baseline": m_base,
        "monthly_opex_candidate": m_cand,
        "annual_opex_baseline": None if m_base is None else m_base * 12,
        "annual_opex_candidate": None if m_cand is None else m_cand * 12,
        "monthly_savings": savings,
        "annual_savings": None if savings is None else savings * 12,
        "cost_reduction_pct": reduction,
        "investment": investment,
        "payback_months": payback,
        "roi_pct": roi,
        "break_even_volume": breakeven,
        "tco_baseline": None if m_base is None else m_base * h,
        "tco_candidate": None if m_cand is None else investment + m_cand * h,
        "cost_per_attempt": cand_parts["api"],
        "cost_per_success": cps,
        "unit_cost_baseline": base_unit,
        "unit_cost_candidate": cand_unit,
        "parts_baseline": base_parts,
        "parts_candidate": cand_parts,
        "reasons": {k: v for k, v in reasons.items() if v},
    }


KINDS = {
    "monthly_opex_baseline": "estimated", "monthly_opex_candidate": "estimated",
    "annual_opex_baseline": "projected", "annual_opex_candidate": "projected",
    "monthly_savings": "projected", "annual_savings": "projected", "cost_reduction_pct": "projected",
    "investment": "assumption", "payback_months": "projected", "roi_pct": "projected",
    "break_even_volume": "projected", "tco_baseline": "projected", "tco_candidate": "projected",
    "cost_per_attempt": "measured", "cost_per_success": "measured",
}


def _scenario_inputs(base: ArmMeasure | None, cand: ArmMeasure, a: dict, which: str) -> dict:
    if which == "base":
        return dict(a)
    lo_hi = 0 if which == "conservative" else 1
    s = dict(a)
    if a.get("success_rate") is None and cand.success_rate_ci:
        s["success_rate"] = cand.success_rate_ci[lo_hi]
    f = 1.2 if which == "conservative" else 0.9
    s["input_tokens_per_task"] = (a.get("input_tokens_per_task") or cand.input_tokens) * f
    s["output_tokens_per_task"] = (a.get("output_tokens_per_task") or cand.output_tokens) * f
    s["implementation_cost"] = a["implementation_cost"] * (1.5 if which == "conservative" else 0.8)
    # Every change works against the candidate in the conservative case: the baseline gets the
    # favorable end of its own interval.
    if base is not None and base.success_rate_ci:
        s["_baseline_success_rate"] = base.success_rate_ci[1 - lo_hi]
    return s


SCENARIO_RULES = {
    "conservative": "Candidate success rate at the lower end of its 95% CI and the baseline's at the upper end, "
                    "candidate tokens per task +20%, implementation cost +50%.",
    "base": "Measured values and the assumptions as entered.",
    "optimistic": "Candidate success rate at the upper end of its 95% CI and the baseline's at the lower end, "
                  "candidate tokens per task −10%, implementation cost −20%.",
}


MC_METHOD = ("Each draw samples success rates from Beta(successes + 1, failures + 1), API cost per attempt by "
             "resampling the measured attempts, price × U(0.5, 1) when the price is unverified (DeepSeek's off-peak "
             "rate is half), human minutes × Triangular(0.5, 1, 1.5) and volume × Triangular(0.8, 1, 1.2).")


def monte_carlo(base: ArmMeasure | None, cand: ArmMeasure, a: dict, draws: int = MC_DRAWS, seed: int = 7) -> dict:
    """Uncertainty in the projection. Each draw samples: success rates from Beta(successes+1,
    failures+1); API cost per attempt by resampling measured attempts; price ×U(0.5, 1) when the
    price is unverified (DeepSeek's off-peak rate is half); human minutes ×Triangular(0.5, 1, 1.5);
    volume ×Triangular(0.8, 1, 1.2)."""
    rng = np.random.default_rng(seed)
    if cand.cost_per_attempt is None or (base is not None and base.cost_per_attempt is None):
        return {"available": False, "reason": "A configuration is unpriced, so cost can't be simulated."}
    out_s, out_roi, out_pb = [], [], []

    def draw_arm(m: ArmMeasure, sr_override=None):
        sr = sr_override if sr_override is not None else rng.beta(m.successes + 1, max(0, m.attempts - m.successes) + 1)
        c = float(np.mean(rng.choice(m.costs, size=len(m.costs)))) if m.costs else m.cost_per_attempt
        return sr, c

    for _ in range(draws):
        s = dict(a)
        s["monthly_volume"] = a["monthly_volume"] * rng.triangular(0.8, 1, 1.2)
        for k in ("review_minutes_per_task", "rework_minutes_per_failure", "manual_minutes_per_task"):
            s[k] = a[k] * rng.triangular(0.5, 1, 1.5)
        csr, ccost = draw_arm(cand, a.get("success_rate"))
        s["success_rate"] = csr
        pm = a["price_multiplier"] * (rng.uniform(0.5, 1.0) if not cand.price_verified else 1.0)
        c2 = _with(cand, cost_per_attempt=ccost)
        b2 = None
        if base is not None:
            bsr, bcost = draw_arm(base)
            b2 = _with(base, cost_per_attempt=bcost, success_rate=bsr)
        s["price_multiplier"] = pm
        r = compute(b2, c2, s)
        if r["monthly_savings"] is not None:
            out_s.append(r["monthly_savings"])
        if r["roi_pct"] is not None:
            out_roi.append(r["roi_pct"])
        if r["payback_months"] is not None:
            out_pb.append(r["payback_months"])

    def summary(x):
        if not x:
            return None
        arr = np.asarray(x)
        counts, edges = np.histogram(arr, bins=30)
        return {"p5": float(np.percentile(arr, 5)), "p50": float(np.percentile(arr, 50)),
                "p95": float(np.percentile(arr, 95)), "mean": float(arr.mean()),
                "histogram": [{"from": float(edges[i]), "to": float(edges[i + 1]), "count": int(c)}
                              for i, c in enumerate(counts)]}

    return {"available": True, "draws": draws, "seed": seed,
            "method": "Monte Carlo simulation, " + f"{draws:,} draws. " + (monte_carlo.__doc__ or "").split("\n", 1)[1]
            .replace("\n   ", "").strip(),
            "monthly_savings": summary(out_s), "roi_pct": summary(out_roi), "payback_months": summary(out_pb),
            "prob_positive_savings": float(np.mean(np.asarray(out_s) > 0)) if out_s else None,
            "prob_payback_within_horizon": (len([p for p in out_pb if p <= a["horizon_months"]]) / draws)}


def _with(m: ArmMeasure, **kw) -> ArmMeasure:
    d = dict(m.__dict__)
    d.update(kw)
    return ArmMeasure(**d)


SENSITIVITY_KEYS = ["monthly_volume", "price_multiplier", "human_hourly_cost", "review_share",
                    "review_minutes_per_task", "rework_minutes_per_failure", "manual_minutes_per_task",
                    "implementation_cost", "infrastructure_monthly", "eval_share"]


def sensitivity(base: ArmMeasure | None, cand: ArmMeasure, a: dict) -> list[dict]:
    """One-at-a-time sensitivity: each assumption at −20% and +20% (success rate at its 95% CI
    bounds), with the change in monthly savings and ROI. Sorted by the size of the swing."""
    ref = compute(base, cand, a)
    rows = []
    keys = [k for k in SENSITIVITY_KEYS if not (base is not None and k == "manual_minutes_per_task")]
    for k in keys:
        if not a.get(k):
            continue
        lo, hi = dict(a), dict(a)
        lo[k], hi[k] = a[k] * 0.8, a[k] * 1.2
        if k in ("review_share", "eval_share"):
            hi[k] = min(1.0, hi[k])
        rows.append(_sens_row(k, ASSUMPTIONS[k][0], "−20%", "+20%", compute(base, cand, lo), compute(base, cand, hi), ref))
    if cand.success_rate_ci and a.get("success_rate") is None:
        lo, hi = dict(a), dict(a)
        lo["success_rate"], hi["success_rate"] = cand.success_rate_ci
        rows.append(_sens_row("success_rate", "Candidate success rate", f"{cand.success_rate_ci[0]:.0%}",
                              f"{cand.success_rate_ci[1]:.0%}", compute(base, cand, lo), compute(base, cand, hi), ref))
    rows.sort(key=lambda r: -(r["savings_swing"] or 0))
    return rows


def _sens_row(key, label, lo_label, hi_label, lo, hi, ref):
    def d(r, k):
        return None if r[k] is None or ref[k] is None else r[k] - ref[k]
    swing = None if lo["monthly_savings"] is None or hi["monthly_savings"] is None else abs(
        hi["monthly_savings"] - lo["monthly_savings"])
    return {"key": key, "label": label, "low": lo_label, "high": hi_label,
            "savings_low": lo["monthly_savings"], "savings_high": hi["monthly_savings"],
            "savings_delta_low": d(lo, "monthly_savings"), "savings_delta_high": d(hi, "monthly_savings"),
            "roi_low": lo["roi_pct"], "roi_high": hi["roi_pct"], "savings_swing": swing}


def measures(db: Session, exp: Experiment) -> list[ArmMeasure]:
    return [_measure(db, exp, arm) for arm in exp.arms]


def model(db: Session, exp: Experiment, candidate_arm_id: int, baseline_arm_id: int | None,
          values: dict | None = None, monte_carlo_draws: int = MC_DRAWS) -> dict:
    """The full financial analysis for one experiment. baseline_arm_id=None compares the
    candidate with doing the task manually."""
    a = defaults()
    for k, v in (values or {}).items():
        if k in ASSUMPTIONS and (v is not None or ASSUMPTIONS[k][1] is None):
            a[k] = v
    ms = {m.arm_id: m for m in measures(db, exp)}
    cand = ms.get(candidate_arm_id)
    if cand is None:
        raise ValueError("Candidate configuration is not part of this experiment")
    base = ms.get(baseline_arm_id) if baseline_arm_id is not None else None
    if baseline_arm_id is not None and base is None:
        raise ValueError("Baseline configuration is not part of this experiment")
    if baseline_arm_id is not None and baseline_arm_id == candidate_arm_id:
        raise ValueError("The candidate and the baseline are the same configuration")

    result = compute(base, cand, a)
    scenarios = {w: compute(base, cand, _scenario_inputs(base, cand, a, w)) for w in ("conservative", "base", "optimistic")}
    scale = []
    for v in SCALE_POINTS:
        r = compute(base, cand, {**a, "monthly_volume": v})
        scale.append({"volume": v, **{k: r[k] for k in ("monthly_opex_baseline", "monthly_opex_candidate",
                                                        "monthly_savings", "annual_savings", "payback_months",
                                                        "roi_pct")}})
    warnings = []
    for m in (cand, base):
        if m is None:
            continue
        if not m.local and not m.price_verified:
            warnings.append(f"{m.label}: cost uses an unverified price. Confirm it in Settings.")
        if m.cost_per_attempt is None:
            warnings.append(f"{m.label}: no price, so its costs are not defined (never treated as $0).")
        if m.attempts < 10:
            warnings.append(f"{m.label}: only {m.attempts} measured attempts; treat projections as indicative.")
    if exp.data_source == "demo":
        warnings.insert(0, "Simulated data: these figures come from demo runs, not real measurements.")

    def arm_out(m: ArmMeasure | None):
        if m is None:
            return {"label": "Manual process (no AI)", "manual": True,
                    "unit_cost": _manual_unit(a), "note": "Manual time per task × labor cost (assumptions)."}
        return {"arm_id": m.arm_id, "label": m.label, "model": m.model, "provider": m.provider,
                "architecture": m.architecture, "agents": m.agents, "local": m.local, "attempts": m.attempts,
                "successes": m.successes, "success_rate": m.success_rate, "success_rate_ci": m.success_rate_ci,
                "cost_per_attempt": m.cost_per_attempt, "input_tokens": m.input_tokens, "output_tokens": m.output_tokens,
                "cached_tokens": m.cached_tokens, "reasoning_tokens": m.reasoning_tokens, "latency_s": m.latency_s,
                "judge_cost_per_attempt": m.judge_cost_per_attempt, "judge_cost_per_call": m.judge_cost_per_call,
                "price_in": m.in_price, "price_out": m.out_price,
                "price_verified": m.price_verified, "components": m.breakdown}

    return {
        "experiment": {"id": exp.id, "name": exp.name, "data_source": exp.data_source},
        "baseline": arm_out(base),
        "candidate": arm_out(cand),
        "assumptions": assumption_list(a),
        "result": result,
        "kinds": KINDS,
        "scenarios": scenarios,
        "scenario_rules": SCENARIO_RULES,
        "scale": scale,
        "monte_carlo": monte_carlo(base, cand, a, monte_carlo_draws),
        "sensitivity": sensitivity(base, cand, a),
        "sensitivity_method": "One-at-a-time sensitivity analysis: each assumption at −20% and +20% of its value "
                              "(candidate success rate at its 95% bootstrap CI bounds), others held fixed.",
        "warnings": warnings,
        "formulas": {
            "Task success rate": "Successful tasks / total attempted tasks",
            "Cost per attempt": "Total execution cost / total attempted tasks",
            "Cost per successful task": "Total execution cost / successful tasks",
            "Monthly operating cost": "Volume × (API + evaluation + human review + failure handling + electricity "
                                      "per task) + infrastructure per month",
            "Cost reduction %": "(Baseline cost − optimized cost) / baseline cost × 100",
            "Return on investment": "(Financial benefits − total investment) / total investment × 100, where "
                                    "benefits = monthly savings × horizon",
            "Payback period": "Initial investment / net monthly savings",
            "Break-even volume": "(Investment / horizon + candidate fixed cost − baseline fixed cost) / "
                                 "(baseline cost per task − candidate cost per task)",
            "Total cost of ownership": "Investment + monthly operating cost × horizon",
        },
    }
