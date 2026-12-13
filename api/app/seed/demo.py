"""Synthetic demo data. Every row is marked data_source='demo' and the UI labels
it as simulated. Nothing here is a measured result.

The generator is seeded, so every install gets the same demo.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents.architectures import BUILTINS
from ..models import (
    AgentConfiguration,
    BenchmarkTask,
    Dataset,
    EvaluationResult,
    ExecutionTrace,
    Experiment,
    ExperimentArm,
    ExperimentRun,
    OptimizationRecommendation,
)
from .base import DATASET_NAME

# Simulated models. Prices are invented for the demo and labeled as such.
MODELS = {
    "gemma-3-4b": dict(provider="lmstudio", quality=0.52, tok_s=10, in_price=0.0, out_price=0.0, out_tokens=220),
    "gpt-oss-20b": dict(provider="lmstudio", quality=0.66, tok_s=4, in_price=0.0, out_price=0.0, out_tokens=320),
    "hosted-small (simulated)": dict(provider="demo-hosted", quality=0.74, tok_s=90, in_price=0.8, out_price=4.0,
                                     out_tokens=260),
    "hosted-large (simulated)": dict(provider="demo-hosted", quality=0.86, tok_s=55, in_price=3.0, out_price=15.0,
                                     out_tokens=300),
}
ARCH_BOOST = {"single": 0.0, "two": 0.06, "four": 0.09, "eight": 0.10}
DIFF_PENALTY = {"beginner": 0.0, "intermediate": -0.08, "advanced": -0.18, "expert": -0.25}
FAIL_TYPES_BY_ARCH = {
    "single": ["incorrect_reasoning", "failed_acceptance_criteria", "invalid_output_format", "hallucination", "timeout"],
    "two": ["incorrect_reasoning", "failed_acceptance_criteria", "invalid_output_format", "hallucination", "api_error"],
    "four": ["failed_acceptance_criteria", "incorrect_reasoning", "agent_communication_failure", "timeout", "rate_limit"],
    "eight": ["agent_communication_failure", "dependency_failure", "timeout", "context_overflow",
              "failed_acceptance_criteria", "rate_limit", "infinite_loop"],
}

AGENT_LEVEL_FAILURES = {"agent_communication_failure", "dependency_failure", "timeout", "context_overflow",
                        "rate_limit", "infinite_loop", "api_error"}

EXPERIMENTS = [
    dict(name="Does adding agents help? (hosted-small)", days_ago=84, reps=3,
         hypothesis="More agents raise completion rates, with diminishing returns and rising cost.",
         arms=[("single", "hosted-small (simulated)", True), ("two", "hosted-small (simulated)", False),
               ("four", "hosted-small (simulated)", False), ("eight", "hosted-small (simulated)", False)]),
    dict(name="Model shoot-out, single agent", days_ago=77, reps=3,
         hypothesis="The large hosted model is worth its price on advanced tasks only.",
         arms=[("single", "hosted-large (simulated)", True), ("single", "hosted-small (simulated)", False),
               ("single", "gpt-oss-20b", False), ("single", "gemma-3-4b", False)]),
    dict(name="Reviewer value: one vs two agents", days_ago=70, reps=3,
         hypothesis="A reviewer agent cuts format errors enough to pay for itself.",
         arms=[("single", "hosted-small (simulated)", True), ("two", "hosted-small (simulated)", False)]),
    dict(name="Eight agents: large vs small model", days_ago=63, reps=2,
         hypothesis="An eight-agent team on the small model matches one large agent at lower cost.",
         arms=[("single", "hosted-large (simulated)", True), ("eight", "hosted-small (simulated)", False)]),
    dict(name="Local models for routine tasks", days_ago=56, reps=3,
         hypothesis="Local models handle beginner tasks well enough to route them off the paid API.",
         arms=[("single", "hosted-small (simulated)", True), ("two", "gpt-oss-20b", False),
               ("single", "gemma-3-4b", False)], difficulty=["beginner"]),
    dict(name="Four-agent pipeline cost check", days_ago=49, reps=3,
         hypothesis="A planner-executor-tester-reviewer pipeline improves quality on advanced tasks.",
         arms=[("single", "hosted-large (simulated)", True), ("four", "hosted-large (simulated)", False)]),
    dict(name="SQL generation deep dive", days_ago=42, reps=3, categories=["sql_generation"],
         hypothesis="SQL tasks need a reviewer more than a bigger model.",
         arms=[("single", "hosted-small (simulated)", True), ("two", "hosted-small (simulated)", False),
               ("single", "hosted-large (simulated)", False)]),
    dict(name="Code tasks: single vs eight", days_ago=35, reps=3,
         categories=["software_development", "bug_fixing"],
         hypothesis="The 9to5 roster pays off on coding tasks.",
         arms=[("single", "hosted-small (simulated)", True), ("eight", "hosted-small (simulated)", False)]),
    dict(name="Two agents on gpt-oss-20b", days_ago=26, reps=2,
         hypothesis="A local two-agent setup is good enough for reasoning tasks.",
         arms=[("single", "gpt-oss-20b", True), ("two", "gpt-oss-20b", False)]),
    dict(name="Routing candidate, holdout validation", days_ago=14, reps=3, split="holdout",
         hypothesis="The routed configuration holds its quality on unseen tasks.",
         arms=[("single", "hosted-large (simulated)", True), ("two", "hosted-small (simulated)", False)]),
    dict(name="Eight agents at full scale (stopped by budget)", days_ago=6, reps=3, status="budget_exhausted",
         hypothesis="Eight agents on the large model maximize quality.",
         arms=[("eight", "hosted-large (simulated)", True)]),
]


def _clip(x, lo=0.02, hi=0.98):
    return max(lo, min(hi, x))


def seed_demo(db: Session) -> bool:
    """Returns True if demo data was created, False if it already existed."""
    if db.execute(select(Experiment.id).where(Experiment.data_source == "demo").limit(1)).first():
        return False
    rng = random.Random(20261212)
    ds = db.execute(select(Dataset).where(Dataset.name == DATASET_NAME)).scalar_one()
    all_tasks = list(db.execute(select(BenchmarkTask).where(BenchmarkTask.dataset_id == ds.id)).scalars())
    configs = {c.architecture: c for c in db.execute(
        select(AgentConfiguration).where(AgentConfiguration.builtin.is_(True))).scalars()}
    now = datetime.now(UTC)

    for spec in EXPERIMENTS:
        split = spec.get("split", "dev")
        tasks = [t for t in all_tasks if t.split == split]
        if "categories" in spec:
            tasks = [t for t in all_tasks if t.category in spec["categories"]]
        if "difficulty" in spec:
            tasks = [t for t in tasks if t.difficulty in spec["difficulty"]]
        started = now - timedelta(days=spec["days_ago"], hours=rng.randint(0, 8))
        exp = Experiment(
            name=spec["name"], description="Simulated experiment for the demo.", hypothesis=spec["hypothesis"],
            dataset_id=ds.id, data_source="demo", status=spec.get("status", "completed"),
            config={"repetitions": spec["reps"], "concurrency": 4, "split": split, "seed": 7,
                    "params": {"temperature": 0.2, "max_tokens": 512},
                    "metrics": ["success_rate", "quality", "cost_per_success", "latency", "tokens", "failure_rate"],
                    "constraints": {"min_success_rate": 0.8, "max_cost_per_success_usd": 0.05}},
            created_at=started - timedelta(minutes=10), started_at=started,
            status_note="Stopped: the experiment budget cap was reached." if spec.get("status") == "budget_exhausted"
            else "",
        )
        db.add(exp)
        db.flush()
        arms = []
        for arch, model, baseline in spec["arms"]:
            cfg = configs[arch]
            arm = ExperimentArm(experiment_id=exp.id, agent_configuration_id=cfg.id,
                                provider_key=MODELS[model]["provider"], model_id=model,
                                label=f"{BUILTINS[arch][0]} · {model}", is_baseline=baseline,
                                config_snapshot={"spec": cfg.spec, "version": cfg.version})
            db.add(arm)
            arms.append((arm, arch, model))
        db.flush()

        grid = [(a, t, r) for a in arms for t in tasks for r in range(1, spec["reps"] + 1)]
        rng.shuffle(grid)
        cutoff = int(len(grid) * 0.55) if spec.get("status") == "budget_exhausted" else len(grid)
        clock = started
        for i, ((arm, arch, model), task, rep) in enumerate(grid):
            m = MODELS[model]
            roles = BUILTINS[arch][1]["roles"]
            if i >= cutoff:
                db.add(ExperimentRun(experiment_id=exp.id, arm_id=arm.id, task_id=task.id, repetition=rep,
                                     order_index=i, status="budget_exhausted", data_source="demo",
                                     success=False, failure_type="budget_exhaustion"))
                continue
            p = _clip(m["quality"] + ARCH_BOOST[arch] * (1.3 if task.difficulty in ("advanced", "expert") else 0.6)
                      + DIFF_PENALTY[task.difficulty] + rng.gauss(0, 0.04))
            success = rng.random() < p
            quality = _clip(rng.betavariate(8, 2) if success else rng.betavariate(2, 4), 0, 1)
            fail_type = None if success else rng.choice(FAIL_TYPES_BY_ARCH[arch])
            latency = 0.0
            tin = tout = 0
            cost = 0.0
            traces = []
            for step, role in enumerate(roles):
                r_out = int(m["out_tokens"] * rng.uniform(0.5, 1.3))
                r_in = int(180 + len(role.get("depends_on", [])) * m["out_tokens"] * rng.uniform(0.6, 1.0))
                r_lat = (r_out / m["tok_s"] + rng.uniform(0.3, 1.2)) * 1000
                r_cost = (r_in * m["in_price"] + r_out * m["out_price"]) / 1e6
                tin += r_in
                tout += r_out
                cost += r_cost
                latency += r_lat
                traces.append(dict(agent_role=role["name"], stage_index=step, step_index=step, status="completed",
                                   model=model, depends_on=role.get("depends_on", []), input_messages=[],
                                   output="(simulated output)", input_tokens=r_in, output_tokens=r_out,
                                   cost_usd=r_cost, latency_ms=r_lat, attempts=1))
            if fail_type in AGENT_LEVEL_FAILURES:
                # Mark the agent where the failure surfaced, and skip the agents after it.
                k = rng.randrange(len(traces))
                traces[k]["status"] = "failed"
                traces[k]["error"] = fail_type.replace("_", " ")
                traces = traces[: k + 1]
            # Stages run in parallel, so wall-clock time is shorter than the sum for multi-agent runs.
            wall = latency * {"single": 1.0, "two": 1.0, "four": 1.0, "eight": 0.72}[arch]
            retries = rng.choice([0, 0, 0, 0, 1]) + (1 if fail_type in ("rate_limit", "timeout") else 0)
            clock += timedelta(milliseconds=wall / 4)
            run = ExperimentRun(
                experiment_id=exp.id, arm_id=arm.id, task_id=task.id, repetition=rep, order_index=i,
                status="succeeded" if success else "failed", data_source="demo",
                started_at=clock, finished_at=clock + timedelta(milliseconds=wall), latency_ms=wall,
                input_tokens=tin, output_tokens=tout, cost_usd=cost, cost_verified=False, retries=retries,
                success=success, quality_score=quality,
                grading_confidence="deterministic" if task.eval_method != "judge" else "judge_independent",
                failure_type=fail_type, final_output="(simulated output)",
            )
            db.add(run)
            db.flush()
            for t in traces:
                db.add(ExecutionTrace(run_id=run.id, **t))
            db.add(EvaluationResult(run_id=run.id, method=task.eval_method, dimension="primary", score=quality,
                                    passed=success, confidence=run.grading_confidence, details={"simulated": True}))
        exp.finished_at = clock
    db.flush()

    recs = [
        dict(title="Route beginner tasks to gpt-oss-20b",
             current_configuration="Single Agent · hosted-small (simulated) for every task",
             recommended_configuration="Beginner tasks → Two Agents · gpt-oss-20b; the rest stay on hosted-small",
             evidence={"experiments": ["Local models for routine tasks"]}, expected_cost_reduction_pct=31.0,
             expected_quality_impact="-1.8 points success rate (95% CI -6.0 to +2.4)",
             expected_latency_impact="+9 s per routed task", sample_size=72,
             uncertainty="CI on success-rate change crosses zero", risks="Local runs are slower; the queue may back up at peak volume.",
             validation_experiment="Run the routed configuration on the 7 holdout tasks, 3 repetitions."),
        dict(title="Drop the eight-agent team for code tasks",
             current_configuration="Eight Agents · hosted-small (simulated)",
             recommended_configuration="Two Agents · hosted-small (simulated)",
             evidence={"experiments": ["Code tasks: single vs eight", "Reviewer value: one vs two agents"]},
             expected_cost_reduction_pct=68.0, expected_quality_impact="-3.1 points quality (95% CI -8.2 to +1.9)",
             expected_latency_impact="-41 s per task", sample_size=36,
             uncertainty="Fewer than 10 tasks per arm in one source experiment",
             risks="Edge-case checking is lost; watch for regressions in bug-fixing tasks.",
             validation_experiment="Repeat with 6 coding tasks and 5 repetitions per arm."),
        dict(title="Add a reviewer to SQL generation",
             current_configuration="Single Agent · hosted-small (simulated)",
             recommended_configuration="Two Agents · hosted-small (simulated)",
             evidence={"experiments": ["SQL generation deep dive"]}, expected_cost_reduction_pct=-22.0,
             expected_quality_impact="+12 points success rate (95% CI +3 to +21)",
             expected_latency_impact="+6 s per task", sample_size=27,
             uncertainty="Fewer than 10 tasks per arm", risks="Costs rise 22%; worth it only if SQL errors are expensive.",
             validation_experiment="Validate on SQL-03 (holdout) plus new SQL tasks."),
    ]
    for r in recs:
        db.add(OptimizationRecommendation(data_source="demo", **r))
    return True
