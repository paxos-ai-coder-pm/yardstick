"""End-to-end experiment flow on SQLite with a scripted provider."""

from datetime import date

from app.db import session_scope
from app.experiments.executor import execute_experiment
from app.experiments.worker import recover
from app.models import AppSetting, Experiment, ExperimentRun, Job, Model, ModelPricing, Provider
from app.providers import set_override
from app.providers.mock import MockProvider


def ids(client):
    tasks = {t["task_key"]: t["id"] for t in client.get("/api/datasets/1/tasks").json()}
    cfgs = {c["architecture"]: c["id"] for c in client.get("/api/agent-configs").json()}
    return tasks, cfgs


def body(tasks, cfgs, provider="lmstudio", model="google/gemma-3-4b", **kw):
    b = {
        "name": "test", "dataset_id": 1, "task_ids": [tasks["MR-02"], tasks["BD-02"]], "repetitions": 2,
        "arms": [
            {"agent_configuration_id": cfgs["single"], "provider_key": provider, "model_id": model, "is_baseline": True},
            {"agent_configuration_id": cfgs["eight"], "provider_key": provider, "model_id": model},
        ],
    }
    b.update(kw)
    return b


async def test_local_experiment_runs_and_compares(client):
    tasks, cfgs = ids(client)
    est = client.post("/api/experiments/estimate", json=body(tasks, cfgs)).json()
    assert est["decision"] == "ok" and est["cost_usd"] == 0 and est["runs"] == 8
    assert est["model_calls"] == 2 * 2 * (1 + 8)

    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    r = client.post(f"/api/experiments/{exp['id']}/start", json={})
    assert r.status_code == 200 and r.json()["status"] == "queued"
    await execute_experiment(exp["id"])

    runs = client.get(f"/api/experiments/{exp['id']}/runs").json()
    assert len(runs) == 8
    by_task = {}
    for run in runs:
        by_task.setdefault(run["task_key"], set()).add(run["success"])
    # The mock always answers 3: right for MR-02, wrong for BD-02 (1000).
    assert by_task == {"MR-02": {True}, "BD-02": {False}}
    assert {r["order_index"] for r in runs} == set(range(8))

    cmp = client.get(f"/api/experiments/{exp['id']}/comparison").json()
    for arm in cmp["arms"]:
        assert arm["success_rate"] == 0.5
        assert arm["insufficient_sample"] is True
        assert arm["cost_per_success"] == 0
    detail = client.get(f"/api/runs/{runs[0]['id']}").json()
    assert detail["traces"] and detail["evaluations"][0]["dimension"] == "primary"
    assert client.get(f"/api/experiments/{exp['id']}").json()["status"] == "completed"


def _price(model_id: str, inp: float, out: float):
    with session_scope() as s:
        prov = s.query(Provider).filter_by(key="anthropic").one()
        m = Model(provider_id=prov.id, model_id=model_id, display_name=model_id)
        s.add(m)
        s.flush()
        s.add(ModelPricing(model_id=m.id, input_per_mtok=inp, output_per_mtok=out, verified=False,
                           source_note="test", effective_date=date.today()))


def test_paid_model_without_price_is_blocked(client):
    tasks, cfgs = ids(client)
    est = client.post("/api/experiments/estimate", json=body(tasks, cfgs, "anthropic", "claude-x")).json()
    assert est["decision"] == "blocked" and "No price" in est["reasons"][0]


def test_confirmation_and_caps(client):
    tasks, cfgs = ids(client)
    _price("pricey", 30.0, 90.0)  # dollars per million tokens
    exp = client.post("/api/experiments", json=body(tasks, cfgs, "anthropic", "pricey", repetitions=1)).json()
    est = exp["estimate"]
    assert 0.5 < est["cost_usd"] < 2.0 and est["decision"] == "confirm"
    r = client.post(f"/api/experiments/{exp['id']}/start", json={})
    assert r.status_code == 409 and r.json()["detail"]["needs_confirmation"]
    assert client.post(f"/api/experiments/{exp['id']}/start", json={"confirm": True}).status_code == 200

    exp2 = client.post("/api/experiments", json=body(tasks, cfgs, "anthropic", "pricey", repetitions=3)).json()
    assert exp2["estimate"]["decision"] == "blocked"
    assert client.post(f"/api/experiments/{exp2['id']}/start", json={"confirm": True}).status_code == 409


async def test_budget_cap_stops_a_running_experiment(client):
    tasks, cfgs = ids(client)
    _price("pricey", 100.0, 300.0)
    paid = MockProvider(lambda req: "x" * 4000 + "\nFINAL ANSWER: 3")  # ~1000 output tokens per call
    set_override("anthropic", paid)
    try:
        with session_scope() as s:
            s.add(AppSetting(key="budget", value={"experiment_cap_usd": 0.5, "monthly_cap_usd": 20,
                                                   "confirm_threshold_usd": 100}))
        exp = client.post("/api/experiments", json=body(tasks, cfgs, "anthropic", "pricey", repetitions=1,
                                                       max_cost_usd=None)).json()
        with session_scope() as s:
            e = s.get(Experiment, exp["id"])
            e.status = "queued"  # bypass the pre-run estimate to test the runtime guard
        await execute_experiment(exp["id"])
        e = client.get(f"/api/experiments/{exp['id']}").json()
        assert e["status"] == "budget_exhausted"
        assert e["spent_usd"] <= 0.5 + 0.35  # at most one call over the line
        assert e["run_counts"].get("budget_exhausted", 0) >= 1
    finally:
        set_override("anthropic", None)


def test_pause_cancel_duplicate_archive(client):
    tasks, cfgs = ids(client)
    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    eid = exp["id"]
    assert client.post(f"/api/experiments/{eid}/pause").status_code == 409  # drafts can't pause
    client.post(f"/api/experiments/{eid}/start", json={})
    assert client.post(f"/api/experiments/{eid}/pause").json()["status"] == "paused"
    assert client.post(f"/api/experiments/{eid}/resume").json()["status"] == "queued"
    assert client.post(f"/api/experiments/{eid}/cancel").json()["status"] == "cancelled"
    dup = client.post(f"/api/experiments/{eid}/duplicate").json()
    assert dup["status"] == "draft" and len(dup["arms"]) == 2
    assert client.post(f"/api/experiments/{eid}/archive").json()["archived"] is True


def test_recovery_requeues_interrupted_work(client):
    tasks, cfgs = ids(client)
    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    with session_scope() as s:
        s.get(Experiment, exp["id"]).status = "running"
        s.add(Job(kind="run_experiment", payload={"experiment_id": exp["id"]}, status="running"))
    assert recover() == 1
    with session_scope() as s:
        assert s.get(Experiment, exp["id"]).status == "queued"


async def test_restart_resumes_without_rerunning_finished_runs(client):
    tasks, cfgs = ids(client)
    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    with session_scope() as s:
        run = s.query(ExperimentRun).filter_by(experiment_id=exp["id"]).first()
        run.status = "running"  # as if the API crashed mid-run
        s.get(Experiment, exp["id"]).status = "running"
    await execute_experiment(exp["id"])
    with session_scope() as s:
        statuses = [r.status for r in s.query(ExperimentRun).filter_by(experiment_id=exp["id"])]
    assert "running" not in statuses and "pending" not in statuses


async def test_deepseek_is_default_with_seeded_price_and_independent_judge(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "deepseek_api_key", "test-key")
    calls = []
    set_override("deepseek", MockProvider(lambda req: calls.append(req.model) or (
        '{"scores": {"correctness": 5, "completeness": 5, "relevance": 5, "coherence": 5, '
        '"instruction_adherence": 5, "factual_consistency": 5, "hallucination": 5}, '
        '"passes_acceptance": true, "reason": "ok"}' if "grade an AI" in req.system_prompt
        else "Answer.\nFINAL ANSWER: Buy")))
    try:
        mode = client.get("/api/mode").json()
        assert mode["default_provider"] == "deepseek" and mode["default_model"] == "deepseek-flash"
        tasks, cfgs = ids(client)
        b = body(tasks, cfgs, "deepseek", "deepseek-flash", repetitions=1, task_ids=[tasks["BD-01"]])
        exp = client.post("/api/experiments", json=b).json()
        est = exp["estimate"]
        assert est["judge"] == {"provider_key": "deepseek", "model_id": "deepseek-v4-pro"}
        assert est["judge_confidence"] == "independent"
        assert 0 < est["cost_usd"] < 0.5 and est["decision"] == "ok"
        assert est["arms"][0]["price_verified"] is False  # seeded prices are marked unverified
        client.post(f"/api/experiments/{exp['id']}/start", json={})
        await execute_experiment(exp["id"])
        e = client.get(f"/api/experiments/{exp['id']}").json()
        assert e["status"] == "completed" and e["spent_usd"] > 0
        run = client.get(f"/api/experiments/{exp['id']}/runs").json()[0]
        assert run["grading_confidence"] == "judge_independent" and run["cost_usd"] > 0
        assert "deepseek-v4-pro" in calls  # the judge is a different model from the one under test
    finally:
        set_override("deepseek", None)
