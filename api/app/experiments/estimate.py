"""Pre-run estimate: model calls, tokens, cost and wall-clock time.

The decision is one of "ok", "confirm" (above the confirmation threshold) or
"blocked" (over a cap, or a paid model has no price).
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import BenchmarkTask, ExecutionTrace, ExperimentArm
from .pricing import LOCAL_PROVIDERS, cost_of, current_price, get_budget, month_spend

# Used only when this machine has no recorded speed for a model yet.
DEFAULT_LOCAL_TOKENS_PER_S = 10.0  # measured for gemma-3-4b on this CPU on 2026-12-12
DEFAULT_API_TOKENS_PER_S = 60.0
JUDGE_IN, JUDGE_OUT = 1500, 600


def measured_speed(db: Session, model: str) -> float | None:
    """Output tokens per second from recorded traces of this model."""
    row = db.execute(
        select(func.sum(ExecutionTrace.output_tokens), func.sum(ExecutionTrace.latency_ms)).where(
            ExecutionTrace.model == model, ExecutionTrace.status == "completed", ExecutionTrace.latency_ms > 0)
    ).one()
    tokens, ms = row
    if not tokens or not ms or tokens < 200:
        return None
    return float(tokens) / (float(ms) / 1000)


def estimate(
    db: Session,
    arms: list[dict],  # {provider_key, model_id, spec}
    tasks: list[BenchmarkTask],
    repetitions: int,
    max_tokens: int,
    concurrency: int,
    judge: dict | None,  # {provider_key, model_id} or None
    experiment_spent: float = 0.0,
) -> dict:
    budget = get_budget(db)
    total_calls = 0
    total_in = total_out = 0
    total_cost = 0.0
    unpriced: list[str] = []
    seconds = 0.0
    arm_rows = []
    avg_out = int(max_tokens * 0.6)

    for arm in arms:
        spec = arm["spec"]
        n_agents = len(spec["roles"])
        a_calls = a_in = a_out = 0
        for t in tasks:
            base = (len(t.description) + len(t.input_data or "")) // 4 + 120
            for role in spec["roles"]:
                deps = len(role.get("depends_on", []))
                a_in += base + deps * avg_out
                a_out += avg_out
                a_calls += 1
        a_calls *= repetitions
        a_in *= repetitions
        a_out *= repetitions
        price = current_price(db, arm["provider_key"], arm["model_id"])
        cost = cost_of(price, a_in, a_out)
        if cost is None:
            unpriced.append(f"{arm['provider_key']}/{arm['model_id']}")
        else:
            total_cost += cost
        local = arm["provider_key"] in LOCAL_PROVIDERS
        speed = measured_speed(db, arm["model_id"]) or (DEFAULT_LOCAL_TOKENS_PER_S if local else DEFAULT_API_TOKENS_PER_S)
        parallel = 1 if local else max(1, concurrency)
        a_seconds = (a_out / speed + a_calls * (1.0 if local else 1.5)) / parallel
        seconds += a_seconds
        total_calls += a_calls
        total_in += a_in
        total_out += a_out
        arm_rows.append({"label": arm.get("label"), "agents": n_agents, "calls": a_calls, "input_tokens": a_in,
                         "output_tokens": a_out, "cost_usd": cost, "seconds": round(a_seconds),
                         "price_verified": price.verified if price else None,
                         "speed_source": "measured" if measured_speed(db, arm["model_id"]) else "default"})

    judge_calls = 0
    judge_cost: float | None = 0.0
    if judge:
        judged = [t for t in tasks if t.eval_method == "judge"]
        judge_calls = len(judged) * repetitions * len(arms)
        jp = current_price(db, judge["provider_key"], judge["model_id"])
        judge_cost = cost_of(jp, judge_calls * JUDGE_IN, judge_calls * JUDGE_OUT)
        if judge_calls and judge_cost is None:
            unpriced.append(f"judge {judge['provider_key']}/{judge['model_id']}")
        elif judge_cost:
            total_cost += judge_cost
        local = judge["provider_key"] in LOCAL_PROVIDERS
        jspeed = measured_speed(db, judge["model_id"]) or (3.0 if local else DEFAULT_API_TOKENS_PER_S)
        seconds += judge_calls * JUDGE_OUT / jspeed
        total_calls += judge_calls

    remaining_month = budget.monthly_cap_usd - month_spend(db)
    remaining_exp = budget.experiment_cap_usd - experiment_spent
    reasons = []
    if unpriced:
        reasons.append("No price is set for " + ", ".join(unpriced) + ". Enter one in Settings before a paid run.")
    if total_cost > remaining_exp + 1e-9:
        reasons.append(f"Estimated ${total_cost:.2f} is over the ${budget.experiment_cap_usd:.2f} experiment cap.")
    if total_cost > remaining_month + 1e-9:
        reasons.append(f"Estimated ${total_cost:.2f} is over the ${max(0, remaining_month):.2f} left this month.")
    if reasons:
        decision = "blocked"
    elif total_cost > budget.confirm_threshold_usd:
        decision = "confirm"
    else:
        decision = "ok"
    return {
        "decision": decision,
        "reasons": reasons,
        "model_calls": total_calls,
        "judge_calls": judge_calls,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": round(total_cost, 4),
        "seconds": round(seconds),
        "arms": arm_rows,
        "caps": {"experiment_cap_usd": budget.experiment_cap_usd, "monthly_cap_usd": budget.monthly_cap_usd,
                 "confirm_threshold_usd": budget.confirm_threshold_usd,
                 "remaining_month_usd": round(remaining_month, 4)},
        "assumptions": f"About {avg_out} output tokens per agent call (60% of the {max_tokens}-token limit). "
                       "Local runs are timed one call at a time.",
    }


def arm_dicts(arms: list[ExperimentArm]) -> list[dict]:
    return [{"provider_key": a.provider_key, "model_id": a.model_id, "spec": a.config_snapshot["spec"],
             "label": a.label} for a in arms]
