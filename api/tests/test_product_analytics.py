from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.db import session_scope
from app.experiments.executor import execute_experiment
from app.models import ProductEvent
from app.product_analytics import metrics, track
from test_experiments import body, ids


def _events(name=None):
    with session_scope() as db:
        q = select(ProductEvent.name, ProductEvent.properties)
        if name:
            q = q.where(ProductEvent.name == name)
        return db.execute(q).all()


def test_demo_seeding_records_no_events(client):
    from app.seed.demo import seed_demo

    with session_scope() as db:
        seed_demo(db)
    assert _events() == []
    m = client.get("/api/analytics/product").json()
    assert m["has_usage"] is False and m["north_star"]["all_time"] == 0
    assert m["adoption"]["activation_rate"] is None


async def test_experiment_lifecycle_emits_events_and_north_star(client):
    tasks, cfgs = ids(client)
    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    assert client.post(f"/api/experiments/{exp['id']}/start", json={}).status_code == 200
    await execute_experiment(exp["id"])

    names = [n for n, _ in _events()]
    assert names.count("experiment_created") == 1 and names.count("experiment_started") == 1
    (done,) = [p for n, p in _events("experiment_completed")]
    assert done["experiment_id"] == exp["id"] and done["status"] == "completed"
    # The mock answers 3, which is right for MR-02 only: 2 arms x 2 repetitions succeed.
    assert done["succeeded"] == 4 and done["qualifying_tasks"] == 4 and done["attempted"] == 8

    m = client.get("/api/analytics/product").json()
    assert m["north_star"]["all_time"] == 4
    assert m["adoption"]["activation_rate"] == 1.0
    assert m["adoption"]["monthly_active_users"] == 1
    assert m["adoption"]["experiments_per_active_user_30d"] == 1.0
    assert m["adoption"]["feature_adoption_30d"]["Experiments"]["users"] == 1


def test_client_page_views_only(client):
    assert client.post("/api/events", json={"name": "page_view", "path": "/roi", "session_id": "abc-1"}).status_code == 204
    assert client.post("/api/events", json={"name": "experiment_completed", "path": "/"}).status_code == 400
    assert client.post("/api/events", json={"name": "page_view", "path": "https://x.example/?q=1"}).status_code == 422
    m = client.get("/api/analytics/product").json()
    assert m["adoption"]["feature_adoption_30d"]["ROI calculator"] == {"users": 1, "share": 1.0}
    assert m["business_value"]["customer_satisfaction"]["status"] == "not_collected"


def test_retention_time_to_success_and_business_value():
    now = datetime(2026, 12, 13, tzinfo=UTC)
    with session_scope() as db:
        def at(name, days_ago, **p):
            track(db, name, **p)
            db.flush()
            ev = db.execute(select(ProductEvent).order_by(ProductEvent.id.desc())).scalars().first()
            ev.occurred_at = now - timedelta(days=days_ago)

        at("page_view", 20, path="/")
        at("experiment_completed", 19.5, qualifying_tasks=3)
        at("page_view", 10, path="/optimization")  # 10 days after first seen: retained in week 1
        at("recommendation_accepted", 10, recommendation_id=1)
        at("recommendation_validated", 9, verdict="validated", cost_reduction_pct=40.0, quality_change=-0.01,
           failure_rate_change=0.0, latency_change_pct=-20.0)
        at("recommendation_validated", 8, verdict="not validated", cost_reduction_pct=-5.0)
        db.flush()
        m = metrics(db, now=now)
        assert db.execute(select(func.count()).select_from(ProductEvent)).scalar_one() == 6
    a, b = m["adoption"], m["business_value"]
    assert a["week1_retention"] == 1.0 and a["retention_eligible_users"] == 1
    assert a["median_hours_to_first_successful_experiment"] == 12.0
    assert a["monthly_active_users"] == 1 and a["daily_active_users"] == 0
    assert m["north_star"] == {**m["north_star"], "all_time": 3, "last_30_days": 3}
    assert b["recommendations_accepted"] == 1 and b["recommendations_validated"] == 1
    # Only the validated change counts as verified savings.
    assert b["verified_cost_per_success_reduction_pct"] == {"count": 1, "median": 40.0}
    assert b["p50_latency_change_pct"]["median"] == -20.0


def test_unknown_events_are_ignored():
    with session_scope() as db:
        track(db, "made_up_event", x=1)
    assert _events() == []
