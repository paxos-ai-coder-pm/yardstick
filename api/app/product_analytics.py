"""Product analytics: the events the spec asks for, and the metrics computed from them.

Events record what a user did (started an experiment, exported a report, opened a page) and the
measured outcome where there is one (a finished experiment, a validated recommendation). Demo
seeding and imports of other tools' history write no events, so every value here comes from real
use of this installation. Until multi-user auth exists every event's actor is "local".
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Experiment, ExperimentRun, ProductEvent

log = logging.getLogger("yardstick.analytics")

# name -> what it records. Anything not listed is rejected.
EVENTS = {
    "page_view": "A page was opened (sent by the web app; feature adoption and active users).",
    "experiment_created": "A live experiment was created.",
    "experiment_started": "A live experiment was started after its estimate passed the budget rules.",
    "experiment_completed": "A live experiment finished; carries its task outcomes and the north-star count.",
    "recommendation_accepted": "A user chose to validate an optimizer recommendation.",
    "recommendation_dismissed": "A user dismissed an optimizer recommendation.",
    "recommendation_validated": "A recommendation's validation experiment finished; carries measured changes.",
    "autonomous_started": "An autonomous optimization run was started.",
    "autonomous_finished": "An autonomous run ended; carries whether a change was kept.",
    "report_exported": "An executive report was downloaded.",
    "import_completed": "LoLo or 9to5 history was imported.",
    "replay_started": "A run was replayed with changes.",
    "ai_explanation_requested": "An AI explanation of a failure was requested.",
    "dataset_uploaded": "A benchmark dataset was uploaded.",
    "agent_config_saved": "An agent configuration or workflow was saved.",
}
CLIENT_EVENTS = {"page_view"}

# Feature adoption: which pages and actions count as using each feature.
FEATURES = {
    "Experiments": ("/experiments", {"experiment_created", "experiment_started"}),
    "Playground": ("/playground", set()),
    "Agent Studio": ("/agents", {"agent_config_saved"}),
    "Traces and replay": ("/traces", {"replay_started"}),
    "Failure analysis": ("/failures", {"ai_explanation_requested"}),
    "ROI calculator": ("/roi", set()),
    "Reports": ("/reports", {"report_exported"}),
    "Optimization": ("/optimization", {"recommendation_accepted", "recommendation_dismissed"}),
    "Autonomous experiments": ("/autonomous", {"autonomous_started"}),
    "Integrations": ("/integrations", {"import_completed"}),
    "Benchmarks and datasets": ("/benchmarks", {"dataset_uploaded"}),
    "Live view": ("/live", set()),
    "Evaluation": ("/evaluations", set()),
    "Cost analytics": ("/costs", set()),
    "Executive summary": ("/summary", set()),
}


def track(db: Session, name: str, actor: str = "local", session_id: str | None = None, **properties) -> None:
    """Record an event in the caller's transaction. Never raises: analytics must not break the action."""
    if name not in EVENTS:
        log.warning("unknown product event %s", name)
        return
    try:
        db.add(ProductEvent(name=name, actor=actor, session_id=session_id, properties=properties))
    except Exception:  # noqa: BLE001
        log.exception("could not record product event %s", name)


def experiment_outcome(db: Session, exp: Experiment) -> dict:
    """Task outcomes for experiment_completed, including the north-star count: tasks that succeeded,
    met the experiment's quality threshold and stayed within the task's cost budget."""
    threshold = float((exp.config or {}).get("quality_threshold", 0.6))
    runs = db.execute(select(ExperimentRun).where(ExperimentRun.experiment_id == exp.id)).scalars().all()
    attempted = [r for r in runs if r.status in ("succeeded", "failed")]
    north = 0
    for r in attempted:
        quality_ok = r.quality_score is None or r.quality_score >= threshold
        budget = r.task.max_cost_usd if r.task else None
        within = r.cost_usd is None or budget is None or r.cost_usd <= budget
        if r.success and quality_ok and within:
            north += 1
    return {"experiment_id": exp.id, "runs": len(runs), "attempted": len(attempted),
            "succeeded": sum(1 for r in attempted if r.success), "qualifying_tasks": north,
            "quality_threshold": threshold, "cost_usd": round(sum(r.cost_usd or 0 for r in runs), 6)}


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


class _Event(NamedTuple):
    name: str
    actor: str
    properties: dict
    occurred_at: datetime


def _feature_of(e: _Event) -> str | None:
    path = (e.properties or {}).get("path", "") if e.name == "page_view" else ""
    for feature, (prefix, names) in FEATURES.items():
        if e.name in names or (path and (path == prefix or path.startswith(prefix + "/"))):
            return feature
    return None


NOT_COLLECTED = {"status": "not_collected"}


def metrics(db: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    rows = db.execute(select(ProductEvent.name, ProductEvent.actor, ProductEvent.properties,
                             ProductEvent.occurred_at).order_by(ProductEvent.occurred_at)).all()
    events = [_Event(n, a, p or {}, _aware(t)) for n, a, p, t in rows]

    def active(days: int) -> set[str]:
        return {e.actor for e in events if e.occurred_at >= now - timedelta(days=days)}

    actors = sorted({e.actor for e in events})
    first_seen = {a: min(e.occurred_at for e in events if e.actor == a) for a in actors}
    completed = [e for e in events if e.name == "experiment_completed"]
    first_success = {}
    for e in completed:
        if (e.properties or {}).get("qualifying_tasks", 0) > 0:
            first_success.setdefault(e.actor, e.occurred_at)

    # Week-1 retention: of actors first seen at least 14 days ago, the share active 7 to 13 days later.
    eligible = [a for a in actors if first_seen[a] <= now - timedelta(days=14)]
    retained = [a for a in eligible if any(e.actor == a and timedelta(days=7) <= e.occurred_at - first_seen[a]
                                           < timedelta(days=14) for e in events)]
    ttfs = [(first_success[a] - first_seen[a]).total_seconds() / 3600 for a in first_success]
    mau = active(30)
    started_30 = [e for e in events if e.name == "experiment_started" and e.occurred_at >= now - timedelta(days=30)]

    adoption = {}
    for feature in FEATURES:
        users = {e.actor for e in events if e.occurred_at >= now - timedelta(days=30) and _feature_of(e) == feature}
        adoption[feature] = {"users": len(users), "share": (len(users) / len(mau)) if mau else None}

    validated = [e.properties or {} for e in events if e.name == "recommendation_validated"]
    kept = [e.properties or {} for e in events if e.name == "autonomous_finished" and (e.properties or {}).get("kept")]

    def deltas(key: str) -> list[float]:
        return [p[key] for p in validated + kept if p.get("verdict", "validated") == "validated"
                and isinstance(p.get(key), (int, float))]

    def summary(vals: list[float]) -> dict:
        return {"count": len(vals), "median": median(vals) if vals else None}

    return {
        "as_of": now.isoformat(),
        "events_recorded": len(events),
        "has_usage": bool(events),
        "north_star": {
            "definition": "Successfully completed AI tasks that met the experiment's quality threshold within "
                          "the task's cost budget, in live experiments.",
            "all_time": sum((e.properties or {}).get("qualifying_tasks", 0) for e in completed),
            "last_30_days": sum((e.properties or {}).get("qualifying_tasks", 0) for e in completed
                                if e.occurred_at >= now - timedelta(days=30)),
        },
        "adoption": {
            "users_seen": len(actors),
            "activation_rate": (len(first_success) / len(actors)) if actors else None,
            "daily_active_users": len(active(1)),
            "weekly_active_users": len(active(7)),
            "monthly_active_users": len(mau),
            "week1_retention": (len(retained) / len(eligible)) if eligible else None,
            "retention_eligible_users": len(eligible),
            "median_hours_to_first_successful_experiment": median(ttfs) if ttfs else None,
            "experiments_per_active_user_30d": (len(started_30) / len(mau)) if mau else None,
            "feature_adoption_30d": adoption,
        },
        "business_value": {
            "verified_cost_per_success_reduction_pct": summary(deltas("cost_reduction_pct")),
            "recommendations_accepted": sum(1 for e in events if e.name == "recommendation_accepted"),
            "recommendations_validated": sum(1 for p in validated if p.get("verdict") == "validated"),
            "quality_change_points": summary(deltas("quality_change")),
            "failure_rate_change_points": summary(deltas("failure_rate_change")),
            "p50_latency_change_pct": summary(deltas("latency_change_pct")),
            "human_review_effort": {**NOT_COLLECTED, "why": "Yardstick doesn't record human review time; the "
                                    "ROI calculator's review figures are assumptions."},
            "customer_satisfaction": {**NOT_COLLECTED, "why": "No satisfaction survey exists yet."},
        },
        "event_counts": {name: sum(1 for e in events if e.name == name) for name in EVENTS},
    }


def change_properties(base: dict, cand: dict, cost_change: dict | None) -> dict:
    """Measured differences between two run_metrics() results, for validation and autonomous events."""

    def diff(key: str, scale: float = 1.0):
        a, b = base.get(key), cand.get(key)
        return None if a is None or b is None else round((b - a) * scale, 4)

    a, b = base.get("latency_p50_ms"), cand.get("latency_p50_ms")
    return {
        "cost_reduction_pct": (cost_change or {}).get("improvement_pct"),
        "quality_change": diff("quality"),
        "failure_rate_change": diff("failure_rate"),
        "latency_change_pct": round((b - a) / a * 100, 2) if a and b is not None else None,
    }
