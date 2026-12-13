import json

from app.analytics import run_metrics
from app.db import session_scope
from app.seed.demo import seed_demo


def test_demo_data_is_labeled_and_big_enough(client):
    with session_scope() as s:
        assert seed_demo(s) is True
        assert seed_demo(s) is False  # idempotent
    exps = client.get("/api/experiments?source=demo").json()
    assert len(exps) >= 10 and all(e["data_source"] == "demo" for e in exps)
    assert client.get("/api/experiments?source=live").json() == []
    d = client.get("/api/dashboard?source=demo").json()
    assert d["kpis"]["attempted"] > 500 and d["recommendations"]
    assert client.get("/api/dashboard?source=live").json()["kpis"]["attempted"] == 0
    f = client.get("/api/dashboard?source=demo&architecture=eight").json()
    assert {a["architecture"] for a in f["architectures"]} == {"eight"}


def test_demo_experiments_cannot_be_started(client):
    with session_scope() as s:
        seed_demo(s)
    eid = client.get("/api/experiments?source=demo").json()[0]["id"]
    assert client.post(f"/api/experiments/{eid}/start", json={}).status_code == 400


def test_upload_validation(client):
    bad = [{"task_key": "A", "name": "x", "description": "d", "category": "c", "difficulty": "hard",
            "eval_method": "numeric", "eval_config": {}}]
    r = client.post("/api/datasets/upload", data={"name": "mine"},
                    files={"file": ("t.json", json.dumps(bad), "application/json")})
    assert r.status_code == 422
    errors = " ".join(r.json()["detail"]["errors"])
    assert "difficulty" in errors

    good = [{"task_key": "A", "name": "x", "description": "d", "category": "c", "difficulty": "beginner",
             "eval_method": "numeric", "eval_config": {"value": 1}}]
    r = client.post("/api/datasets/upload", data={"name": "mine"},
                    files={"file": ("t.json", json.dumps(good), "application/json")})
    assert r.status_code == 200 and r.json()["version"] == 1
    r = client.post("/api/datasets/upload", data={"name": "mine"},
                    files={"file": ("t.csv", "task_key,name,description,category,difficulty,eval_method,eval_config\n"
                                    'B,y,d,c,expert,exact_match,"{""answer"": ""z""}"\n', "text/csv")})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert client.post("/api/datasets/upload", data={"name": "x"},
                       files={"file": ("t.txt", "hi", "text/plain")}).status_code == 400


def test_local_models_cannot_be_priced(client):
    r = client.post("/api/pricing", json={"provider_key": "lmstudio", "model_id": "m", "input_per_mtok": 1,
                                          "output_per_mtok": 1})
    assert r.status_code == 400


def test_budget_settings_round_trip(client):
    r = client.put("/api/settings/budget", json={"experiment_cap_usd": 3, "monthly_cap_usd": 30,
                                                 "confirm_threshold_usd": 1})
    assert r.json()["experiment_cap_usd"] == 3
    assert client.put("/api/settings/budget", json={"experiment_cap_usd": -1, "monthly_cap_usd": 30,
                                                    "confirm_threshold_usd": 1}).status_code == 422


def test_playground_runs_and_saves_versions(client):
    r = client.post("/api/playground/run", json={"targets": [{"provider_key": "lmstudio", "model_id": "m"}],
                                                 "user_prompt": "hi"})
    assert r.status_code == 200 and r.json()["results"][0]["ok"]
    a = client.post("/api/playground/configs", json={"name": "p", "config": {}}).json()
    b = client.post("/api/playground/configs", json={"name": "p", "config": {}}).json()
    assert (a["version"], b["version"]) == (1, 2)
    assert client.post(f"/api/playground/configs/{a['id']}/duplicate").json()["name"] == "p (copy)"


def test_custom_architecture_validation(client):
    bad = {"name": "c", "spec": {"roles": [{"name": "a", "depends_on": ["zz"]}], "stages": [["a"]], "final_role": "a"}}
    assert client.post("/api/agent-configs", json=bad).status_code == 422


def _run(status="succeeded", success=True, quality=1.0, conf="deterministic", cost=0.01, task=1):
    return {"status": status, "success": success, "quality_score": quality, "grading_confidence": conf,
            "latency_ms": 1000.0, "cost_usd": cost, "cost_verified": True, "input_tokens": 1, "output_tokens": 1,
            "retries": 0, "failure_type": None if success else "failed_acceptance_criteria", "task_id": task}


def test_low_confidence_judge_runs_leave_headline_metrics():
    m = run_metrics([_run(), _run(success=False, quality=0.0, conf="judge_low_confidence", status="failed")])
    assert m["success_rate"] == 1.0 and m["low_confidence_runs"] == 1
    assert m["failure_rate"] == 0.5  # still counted as an attempt


def test_zero_denominators_and_unknown_costs():
    m = run_metrics([_run(success=False, status="failed", quality=0.0)])
    assert m["cost_per_success"] is None
    m = run_metrics([_run(cost=None)])
    assert m["cost_complete"] is False
    assert run_metrics([])["success_rate"] is None
