"""Regression tests for the problems found in the December 2026 project review.

Each test names the review finding it covers. Providers are scripted; no paid API is called."""

import asyncio
import json
from datetime import date

from app.db import session_scope
from app.experiments.executor import execute_experiment
from app.models import (
    AppSetting,
    BenchmarkTask,
    BudgetLedger,
    Experiment,
    ExperimentRun,
    Model,
    ModelPricing,
    Provider,
)
from app.providers import set_override
from app.providers.mock import MockProvider

JUDGE_OK = ('{"scores": {"correctness": 5, "completeness": 5, "relevance": 5, "coherence": 5, '
            '"instruction_adherence": 5, "factual_consistency": 5, "hallucination": 5}, '
            '"passes_acceptance": true, "reason": "ok"}')


def _ids(client):
    tasks = {t["task_key"]: t["id"] for t in client.get("/api/datasets/1/tasks").json()}
    cfgs = {c["architecture"]: c["id"] for c in client.get("/api/agent-configs").json() if c["builtin"]}
    return tasks, cfgs


def _body(tasks, cfgs, provider="lmstudio", model="google/gemma-3-4b", **kw):
    b = {"name": "t", "dataset_id": 1, "task_ids": [tasks["MR-02"]], "repetitions": 1,
         "arms": [{"agent_configuration_id": cfgs["single"], "provider_key": provider, "model_id": model,
                   "is_baseline": True}]}
    b.update(kw)
    return b


def _price(provider_key: str, model_id: str, inp: float, out: float, effective: date | None = None):
    with session_scope() as s:
        prov = s.query(Provider).filter_by(key=provider_key).one()
        m = s.query(Model).filter_by(provider_id=prov.id, model_id=model_id).one_or_none()
        if m is None:
            m = Model(provider_id=prov.id, model_id=model_id, display_name=model_id)
            s.add(m)
            s.flush()
        s.add(ModelPricing(model_id=m.id, input_per_mtok=inp, output_per_mtok=out, verified=False,
                           source_note="test", effective_date=effective or date.today()))


def _budget(**v):
    with session_scope() as s:
        row = s.get(AppSetting, "budget")
        value = {"experiment_cap_usd": 2.0, "monthly_cap_usd": 20.0, "confirm_threshold_usd": 100.0, **v}
        if row is None:
            s.add(AppSetting(key="budget", value=value))
        else:
            row.value = value


def _queue(eid: int) -> None:
    with session_scope() as s:
        s.get(Experiment, eid).status = "queued"


class SlowMock(MockProvider):
    """Answers after a short wait, so concurrent calls overlap, and never writes more than max_tokens."""

    async def complete(self, req):
        await asyncio.sleep(0.05)
        return await super().complete(req)


def _fill(req) -> str:
    return "x" * max(0, req.max_tokens * 4 - 40) + "\nFINAL ANSWER: 3"


# ---------------------------------------------------------------- spending

async def test_01_concurrent_calls_cannot_pass_the_experiment_cap(client):
    tasks, cfgs = _ids(client)
    _price("anthropic", "pricey", 100.0, 300.0)
    set_override("anthropic", SlowMock(_fill))
    try:
        _budget(experiment_cap_usd=0.5)
        b = _body(tasks, cfgs, "anthropic", "pricey", repetitions=3, concurrency=3,
                  task_ids=[tasks["MR-02"], tasks["BD-02"]])
        exp = client.post("/api/experiments", json=b).json()
        _queue(exp["id"])
        await execute_experiment(exp["id"])
        e = client.get(f"/api/experiments/{exp['id']}").json()
        assert e["status"] == "budget_exhausted"
        assert 0 < e["spent_usd"] <= 0.5  # reservations held before each call: never over the cap
    finally:
        set_override("anthropic", None)


async def test_02_paid_judge_is_blocked_when_the_caps_are_spent(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "deepseek_api_key", "test-key")
    judge = MockProvider(lambda req: JUDGE_OK)
    set_override("deepseek", judge)
    try:
        tasks, cfgs = _ids(client)
        exp = client.post("/api/experiments", json=_body(tasks, cfgs, task_ids=[tasks["BD-01"]])).json()
        assert exp["config"]["judge"]["provider_key"] == "deepseek"
        _budget(experiment_cap_usd=0.0, monthly_cap_usd=0.0)
        _queue(exp["id"])
        await execute_experiment(exp["id"])
        assert judge.calls == []  # the agent is local and free; the paid judge never ran
        with session_scope() as s:
            assert s.query(BudgetLedger).count() == 0
            run = s.query(ExperimentRun).filter_by(experiment_id=exp["id"]).one()
            assert run.status == "budget_exhausted" and "Grading blocked" in run.error
    finally:
        set_override("deepseek", None)


def test_03_a_role_on_an_unpriced_model_blocks_the_estimate(client):
    from app.experiments.estimate import estimate

    spec = {"roles": [{"name": "a", "system": "s", "model": "unpriced-x", "max_tokens": 8192}],
            "stages": [["a"]], "final_role": "a"}
    with session_scope() as s:
        tasks = s.query(BenchmarkTask).filter_by(task_key="MR-02").all()
        est = estimate(s, [{"provider_key": "deepseek", "model_id": "deepseek-flash", "spec": spec}], tasks, 1, 512,
                       1, None)
    assert est["decision"] == "blocked" and any("unpriced-x" in r for r in est["reasons"])


async def test_03_a_role_on_an_unpriced_model_never_calls_it(client):
    from app.agents.runner import BudgetExhausted, run_architecture

    calls = []

    async def check(model, est_in, max_out):
        calls.append((model, max_out))
        if model == "unpriced-x":
            raise BudgetExhausted("no price")

    spec = {"roles": [{"name": "a", "system": "s", "model": "unpriced-x", "max_tokens": 8192}],
            "stages": [["a"]], "final_role": "a"}
    p = MockProvider()
    r = await run_architecture(spec, "t", p, "priced-model", budget_check=check)
    assert r.status == "budget_exhausted" and p.calls == [] and calls == [("unpriced-x", 8192)]


def test_04_an_empty_task_selection_is_refused(client):
    tasks, cfgs = _ids(client)
    r = client.post("/api/experiments/estimate", json=_body(tasks, cfgs, task_ids=[]))
    assert r.status_code == 400
    r = client.post("/api/experiments", json=_body(tasks, cfgs, task_ids=[999_999]))
    assert r.status_code == 400 and "999999" in r.json()["detail"]


async def test_05_pause_before_pickup_is_honored(client, mock_provider):
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    assert client.post(f"/api/experiments/{exp['id']}/pause").json()["status"] == "paused"
    await execute_experiment(exp["id"])
    assert mock_provider.calls == []
    assert client.get(f"/api/experiments/{exp['id']}").json()["status"] == "paused"


async def test_05_cancel_during_the_last_call_ends_cancelled(client):
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs)).json()

    def cancel_then_answer(req):
        with session_scope() as s:
            s.get(Experiment, exp["id"]).status = "cancelled"
        return "FINAL ANSWER: 3"

    set_override("lmstudio", MockProvider(cancel_then_answer))
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    e = client.get(f"/api/experiments/{exp['id']}").json()
    assert e["status"] == "cancelled" and e["finished_at"]
    runs = client.get(f"/api/experiments/{exp['id']}/runs").json()
    assert [r["status"] for r in runs] == ["cancelled"]  # not graded as succeeded


async def test_20_one_broken_run_does_not_strand_the_others(client, monkeypatch):
    import app.experiments.executor as ex

    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs, task_ids=[tasks["MR-02"], tasks["BD-02"]])).json()
    real = ex.grade
    seen = []

    async def flaky(task, *a, **k):
        seen.append(task.task_key)
        if task.task_key == "BD-02":
            raise KeyError("setup")
        return await real(task, *a, **k)

    monkeypatch.setattr(ex, "grade", flaky)
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    statuses = {r["task_key"]: r["status"] for r in client.get(f"/api/experiments/{exp['id']}/runs").json()}
    assert statuses == {"MR-02": "succeeded", "BD-02": "failed"}
    assert client.get(f"/api/experiments/{exp['id']}").json()["status"] == "completed"


def test_30_a_future_price_does_not_apply_yet(client):
    from app.experiments.pricing import current_price

    _price("anthropic", "later", 1.0, 2.0)
    _price("anthropic", "later", 50.0, 90.0, effective=date(2099, 1, 1))
    with session_scope() as s:
        p = current_price(s, "anthropic", "later")
    assert (p.input_per_mtok, p.output_per_mtok) == (1.0, 2.0)


def test_30_a_cached_input_rate_can_be_entered(client):
    r = client.post("/api/pricing", json={"provider_key": "anthropic", "model_id": "c", "input_per_mtok": 3,
                                          "output_per_mtok": 15, "cached_input_per_mtok": 0.3})
    assert r.status_code == 200
    row = next(p for p in client.get("/api/pricing").json() if p["model_id"] == "c")
    assert row["cached_input_per_mtok"] == 0.3


# ---------------------------------------------------------------- results

def test_10_cancelled_pairs_are_not_shared_tasks():
    from app.stats import paired_improvement

    def run(t, st, c):
        return {"task_id": t, "status": st, "success": True, "quality_score": 1, "latency_ms": 1, "cost_usd": c,
                "grading_confidence": "deterministic"}

    base = [run(1, "succeeded", 0.02)] + [run(t, "cancelled", 0.01) for t in range(2, 11)]
    cand = [run(1, "succeeded", 0.001)] + [run(t, "cancelled", 0.01) for t in range(2, 11)]
    r = paired_improvement(base, cand, "cost_per_success")
    assert r["tasks"] == 1 and r["insufficient_sample"] is True and r["ci"] is None


def test_36_pooled_repeats_are_all_paired():
    from app.stats import paired_tests

    def run(exp, ok):
        return {"experiment_id": exp, "task_id": 1, "repetition": 1, "status": "succeeded" if ok else "failed",
                "success": ok, "quality_score": None, "grading_confidence": "deterministic"}

    t = paired_tests([run(1, True), run(2, True)], [run(1, False), run(2, True)])
    assert t["success"]["pairs"] == 2 and t["success"]["baseline_only"] == 1


async def test_13_a_malformed_judge_reply_is_a_grading_failure():
    from app.evaluation.judge import judge

    for reply in ('{"scores": {"correctness": 7, "completeness": 7, "relevance": 7, "coherence": 7, '
                  '"instruction_adherence": 7, "factual_consistency": 7, "hallucination": 7}, "passes_acceptance": true}',
                  JUDGE_OK.replace("true", '"false"')):
        g, _, _ = await judge(MockProvider(lambda req, r=reply: r), "deepseek", "j", "m", "t", "r", "a", "FINAL ANSWER: x", {})
        assert g.passed is False and g.failure_type == "tool_execution_failure" and g.score == 0.0
    g, _, _ = await judge(MockProvider(lambda req: JUDGE_OK.replace(": 5", ': "5"')), "deepseek", "j", "m", "t", "r",
                          "a", "FINAL ANSWER: x", {})
    assert g.passed and g.score == 1.0  # a quoted number is still a number


def test_12_a_role_model_judging_its_own_work_is_self_judged():
    from app.agents.routing import participating_models
    from app.evaluation.judge import confidence_label

    spec = {"roles": [{"name": "a", "model": "judge-model"}, {"name": "b"}]}
    tested = participating_models(spec, "arm-model")
    assert tested == {"arm-model", "judge-model"}
    assert confidence_label("deepseek", "judge-model", tested) == "self_judged"


async def test_14_uploaded_input_data_reaches_the_model(client, mock_provider):
    with session_scope() as s:
        t = BenchmarkTask(dataset_id=1, task_key="U-1", name="u", category="data_analysis", difficulty="beginner",
                          eval_method="numeric", eval_config={"value": 3}, split="dev", description="Add the numbers.",
                          input_data="UNIQUE-MARKER 1 2", reference_answer="3", acceptance_criteria="",
                          expected_outcome="", max_time_s=900, max_cost_usd=0.25)
        s.add(t)
        s.flush()
        tid = t.id
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs, task_ids=[tid])).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    assert any("UNIQUE-MARKER" in c.user_prompt for c in mock_provider.calls)


def test_15_uploads_with_unusable_grading_configs_are_refused(client):
    rows = [
        {"task_key": "S", "name": "s", "description": "d", "category": "c", "difficulty": "beginner",
         "eval_method": "sql_result", "eval_config": {"expected": [[1]]}},
        {"task_key": "C", "name": "c", "description": "d", "category": "c", "difficulty": "beginner",
         "eval_method": "contains_all", "eval_config": {"terms": []}},
        {"task_key": "T", "name": "t", "description": "d", "category": "c", "difficulty": "beginner",
         "eval_method": "numeric", "eval_config": {"value": 1}, "max_time_s": "soon"},
    ]
    r = client.post("/api/datasets/upload", data={"name": "bad"},
                    files={"file": ("t.json", json.dumps(rows), "application/json")})
    assert r.status_code == 422
    errors = " ".join(r.json()["detail"]["errors"])
    assert "setup" in errors and "terms" in errors and "max_time_s" in errors


async def test_33_the_random_seed_is_kept(client, mock_provider):
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    with session_scope() as s:
        assert isinstance(s.get(Experiment, exp["id"]).config.get("seed"), int)


async def test_32_an_archived_experiment_still_compares(client, mock_provider):
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    client.post(f"/api/experiments/{exp['id']}/archive")
    cmp = client.get(f"/api/experiments/{exp['id']}/comparison").json()
    assert cmp["arms"][0]["attempted"] == 1


def test_53_graders_reject_conflicting_or_mistyped_answers():
    from app.evaluation.graders import contains_all, exact_match, json_schema

    assert not exact_match("FINAL ANSWER: Ana\nBen", {"answer": "Ana"}).passed
    assert exact_match("FINAL ANSWER: Ana", {"answer": "Ana"}).passed
    terms = {"terms": [["30 June"], ["14"], ["410,000"]]}
    assert not contains_all("FINAL ANSWER: 30 June 1400 410,000,000", terms).passed
    assert contains_all("FINAL ANSWER: Closes 30 June; 14 staff; saves $410,000.", terms).passed
    cfg = {"schema": {"type": "array"}, "expected_items": [{"quantity": 1}]}
    assert not json_schema('```json\n[{"quantity": true}]\n```', cfg).passed


def test_54_unordered_sql_compares_numbers_by_value():
    from app.evaluation.graders import sql_result

    assert sql_result("```sql\nSELECT 1\n```", {"setup": "", "expected": [[1.0]]}).passed
    assert not sql_result("```sql\nSELECT 1\n```", {"setup": "", "expected": [[1], [1]]}).passed  # duplicates count
    blocked = sql_result("```sql\nSELECT 1\n```", {"setup": "ATTACH DATABASE 'x.db' AS x;", "expected": [[1]]})
    assert not blocked.passed and blocked.failure_type == "tool_execution_failure"


async def test_55_unit_tests_need_one_result_per_test(monkeypatch):
    import app.evaluation.sandbox as sb

    code = "```python\ndef f():\n    return 1\n```"
    cfg = {"tests": ["assert f() == 1"]}
    monkeypatch.setattr(sb, "_run_container", lambda script, t: sb.RESULT_MARK + json.dumps({"results": []}))
    assert not (await sb.unit_tests(code, cfg)).passed
    forged = json.dumps({"results": [{"test": "assert f() == 1", "passed": True}]})  # printed without the marker
    monkeypatch.setattr(sb, "_run_container", lambda script, t: forged)
    assert not (await sb.unit_tests(code, cfg)).passed
    monkeypatch.setattr(sb, "_run_container", lambda script, t: "noise\n" + sb.RESULT_MARK + forged)
    assert (await sb.unit_tests(code, cfg)).passed


async def test_56_a_short_embedding_reply_means_no_similarity():
    from app.evaluation.semantic import embedding_similarity

    class OneVector(MockProvider):
        async def embed(self, model, texts):
            return [[1.0, 0.0]]

    set_override("lmstudio", OneVector())
    try:
        assert await embedding_similarity("FINAL ANSWER: a", "b") is None
    finally:
        set_override("lmstudio", None)


# ---------------------------------------------------------------- optimization and autonomous runs

def _auto(client, **kw):
    tasks = client.get("/api/datasets/1/tasks").json()
    cfgs = {c["architecture"]: c["id"] for c in client.get("/api/agent-configs").json() if c["builtin"]}
    dev = [t["id"] for t in tasks if t["split"] == "dev" and t["eval_method"] in ("numeric", "exact_match")]
    b = {"name": "auto", "goal": {"metric": "cost_per_success", "target_pct": 30},
         "baseline": {"agent_configuration_id": cfgs["eight"], "provider_key": "deepseek", "model_id": "deepseek-flash"},
         "agent_configuration_ids": [cfgs["single"]], "dev_task_ids": dev,
         "params": {"max_tokens": 600, "temperature": 0.2, "max_retries": 2, "timeout_s": 300},
         "max_spend_usd": 0.5, "max_iterations": 2}
    b.update(kw)
    return b, tasks


async def test_06_stopping_a_queued_autonomous_run_spends_nothing(client):
    from app.autonomous import execute

    p = MockProvider(lambda req: "FINAL ANSWER: 3")
    set_override("deepseek", p)
    try:
        body, _ = _auto(client)
        r = client.post("/api/autonomous", json=body).json()
        assert client.post(f"/api/autonomous/{r['id']}/start", json={}).status_code == 200
        client.post(f"/api/autonomous/{r['id']}/stop")
        await execute(r["id"])
        d = client.get(f"/api/autonomous/{r['id']}").json()
        assert p.calls == [] and d["spent_usd"] == 0 and d["status"] == "stopped"
    finally:
        set_override("deepseek", None)


def test_09_zero_limits_are_kept_and_every_constraint_is_checked(client):
    from app.autonomous import _constraints_ok

    body, _ = _auto(client, constraints={"max_cost_per_success_usd": 0, "local_only": True})
    r = client.post("/api/autonomous", json=body).json()
    assert r["constraints"]["max_cost_per_success_usd"] == 0
    m = {"success_rate": 1.0, "quality": 1.0, "latency_p95_ms": 1000, "latency_max_ms": 9000,
         "cost_per_success": 0.01, "cost_per_attempt": 0.01, "cost_complete": True}
    broken = _constraints_ok(m, {"local_only": True, "preferred_providers": ["anthropic"],
                                 "max_execution_time_s": 5, "max_cost_per_success_usd": 0}, {"deepseek"})
    assert len(broken) == 4
    assert _constraints_ok(m, {"monthly_budget_usd": 1}, {"deepseek"})  # can't check without a volume: fails


def test_11_development_tasks_cannot_include_holdout_tasks(client):
    body, tasks = _auto(client)
    holdout = next(t["id"] for t in tasks if t["split"] == "holdout")
    body["dev_task_ids"] = [*body["dev_task_ids"], holdout]
    r = client.post("/api/autonomous", json=body)
    assert r.status_code == 422 and str(holdout) in r.json()["detail"]


def test_07_the_plan_is_blocked_when_the_baseline_has_no_price(client):
    body, _ = _auto(client)
    body["baseline"]["model_id"] = "no-price-model"
    r = client.post("/api/autonomous", json=body).json()
    assert r["estimate"]["decision"] == "blocked"
    assert client.post(f"/api/autonomous/{r['id']}/start", json={"confirm": True}).status_code == 409


# ---------------------------------------------------------------- reports and ROI

async def test_16_a_configuration_cannot_be_compared_with_itself(client, mock_provider):
    tasks, cfgs = _ids(client)
    b = _body(tasks, cfgs)
    b["arms"].append({"agent_configuration_id": cfgs["two"], "provider_key": "lmstudio", "model_id": "google/gemma-3-4b"})
    exp = client.post("/api/experiments", json=b).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    arm = exp["arms"][1]["id"]
    r = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": arm,
                                                "baseline_arm_id": arm})
    assert r.status_code == 400
    r = client.post("/api/finance/scenarios", json={"name": "s", "experiment_id": exp["id"], "candidate_arm_id": arm,
                                                    "baseline_arm_id": arm})
    assert r.status_code == 400


async def test_22_the_summary_refuses_an_experiment_from_another_source(client, mock_provider):
    tasks, cfgs = _ids(client)
    exp = client.post("/api/experiments", json=_body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    assert client.get(f"/api/summary?source=demo&experiment_id={exp['id']}").status_code == 400
    assert client.get(f"/api/summary?source=live&experiment_id={exp['id']}").status_code == 200


# ---------------------------------------------------------------- worker

async def test_43_the_worker_survives_a_database_error(monkeypatch):
    import app.experiments.worker as w

    stop = asyncio.Event()
    calls = {"n": 0}

    def claim():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database unavailable")
        stop.set()
        return None

    monkeypatch.setattr(w, "claim", claim)
    monkeypatch.setattr(w, "recover", lambda: 0)
    await asyncio.wait_for(w.worker_loop(stop, poll_s=0.01), timeout=5)
    assert calls["n"] == 2 and w.WORKER_STATE["consecutive_errors"] == 0 and not w.WORKER_STATE["running"]
