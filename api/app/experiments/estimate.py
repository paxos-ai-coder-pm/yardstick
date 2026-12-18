"""Pre-run estimate: model calls, tokens, cost and wall-clock time.

The decision is one of "ok", "confirm" (above the confirmation threshold) or
"blocked" (over a cap, or a paid model has no price).
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents.routing import resolve as resolve_route
from ..agents.runner import role_setting, task_text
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
        n_agents = len(arm["spec"]["roles"])
        a_calls = a_in = a_out = 0
        # Tokens per (provider, model): a routed configuration can use several.
        by_model: dict[tuple[str, str], list[int]] = {}
        for t in tasks:
            spec, prov, model, _ = resolve_route(arm["spec"], arm["provider_key"], arm["model_id"], t)
            # The same text the agents receive (input data included once).
            base = len(task_text(t.description, t.input_data)) // 4 + 120
            for role in spec["roles"]:
                # A role can override the model and token limit; price and size it with its own.
                role_model = role.get("model") or model
                role_out = int(role_setting(role, "max_tokens", max_tokens) * 0.6)
                m = by_model.setdefault((prov, role_model), [0, 0, 0])
                deps = len(role.get("depends_on", []))
                m[0] += base + deps * avg_out
                m[1] += role_out
                m[2] += 1
        cost: float | None = 0.0
        a_seconds = 0.0
        local = False
        verified = True
        for (prov, model), (m_in, m_out, m_calls) in by_model.items():
            m_in, m_out, m_calls = m_in * repetitions, m_out * repetitions, m_calls * repetitions
            a_in, a_out, a_calls = a_in + m_in, a_out + m_out, a_calls + m_calls
            price = current_price(db, prov, model)
            verified = verified and bool(price and price.verified)
            c = cost_of(price, m_in, m_out)
            if c is None:
                unpriced.append(f"{prov}/{model}")
                cost = None
            elif cost is not None:
                cost += c
            m_local = prov in LOCAL_PROVIDERS
            local = local or m_local
            speed = measured_speed(db, model) or (DEFAULT_LOCAL_TOKENS_PER_S if m_local else DEFAULT_API_TOKENS_PER_S)
            parallel = 1 if m_local else max(1, concurrency)
            a_seconds += (m_out / speed + m_calls * (1.0 if m_local else 1.5)) / parallel
        if cost is not None:
            total_cost += cost
        seconds += a_seconds
        total_calls += a_calls
        total_in += a_in
        total_out += a_out
        arm_rows.append({"label": arm.get("label"), "agents": n_agents, "calls": a_calls, "input_tokens": a_in,
                         "output_tokens": a_out, "cost_usd": cost, "seconds": round(a_seconds),
                         "price_verified": verified,
                         "speed_source": "measured" if all(measured_speed(db, m) for _, m in by_model) else "default"})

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
