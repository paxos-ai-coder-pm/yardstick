"""Phase 2: failure classification, statistics, financial model, custom workflows, replay and reports."""

import csv
import io
import json

import pytest

from app.agents.architectures import BUILTINS, stages_from_graph, validate_spec
from app.agents.runner import run_architecture
from app.experiments.executor import execute_experiment
from app.failures import TAXONOMY, classify
from app.providers import ProviderError
from app.providers.mock import MockProvider
from app.stats import mcnemar_exact, paired_permutation_test, paired_tests

from test_experiments import body, ids

# ---------------------------------------------------------------- statistics


def test_mcnemar_exact_matches_the_binomial():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(1, 8) == pytest.approx(2 * 10 / 512)  # P(X<=1), n=9, doubled
    assert mcnemar_exact(5, 5) == 1.0


def test_permutation_test_is_exact_for_small_samples():
    r = paired_permutation_test([0.1] * 12)
    assert r["exact"] and r["permutations"] == 4096
    assert r["p_value"] == pytest.approx(2 / 4096)  # only all-plus and all-minus are as extreme
    assert paired_permutation_test([0.2, -0.2] * 5)["p_value"] == 1.0


def _runs(arm, results, quality=None):
    return [{"task_id": t, "repetition": 1, "status": "succeeded" if ok else "failed", "success": ok,
             "quality_score": (quality or {}).get(t, 1.0 if ok else 0.0), "grading_confidence": "deterministic",
             "arm_id": arm} for t, ok in results.items()]


def test_fewer_than_ten_shared_tasks_is_never_significant():
    base = _runs(1, {t: False for t in range(6)})
    cand = _runs(2, {t: True for t in range(6)})
    r = paired_tests(base, cand)
    assert r["success"]["verdict"] == r["quality"]["verdict"] == "insufficient sample"


def test_large_consistent_difference_is_significant_and_names_its_method():
    base = _runs(1, {t: False for t in range(12)})
    cand = _runs(2, {t: True for t in range(12)})
    r = paired_tests(base, cand)
    assert r["success"]["verdict"] == "significant" and r["success"]["p_value"] < 0.001
    assert r["quality"]["verdict"] == "significant"
    assert "McNemar" in r["success"]["method"] and "permutation" in r["quality"]["method"]


def test_low_confidence_judged_runs_are_left_out_of_tests():
    base = _runs(1, {t: True for t in range(12)})
    cand = _runs(2, {t: False for t in range(12)})
    for r in cand:
        r["grading_confidence"] = "judge_low_confidence"
    assert paired_tests(base, cand)["success"]["pairs"] == 0


# ---------------------------------------------------------------- failure classification

EIGHT = BUILTINS["eight"][1]


def _trace(role, stage, status="completed", output="", **kw):
    return {"agent_role": role, "stage_index": stage, "step_index": stage, "status": status, "output": output,
            "depends_on": [], "attempts": 1, "attempt_log": [], "error": None, "failure_type": None, **kw}


def test_taxonomy_has_the_specs_fifteen_types():
    assert len(TAXONOMY) == 15


def test_communication_failure_is_detected_from_intermediate_outputs():
    task = {"eval_method": "numeric", "eval_config": {"value": 42, "tolerance": 0}}
    traces = [_trace("manager", 0), _trace("architect", 1), _trace("builder_1", 2, output="FINAL ANSWER: 42"),
              _trace("builder_2", 2, output="FINAL ANSWER: 41"), _trace("reviewer", 4, output="FINAL ANSWER: 41")]
    run = {"status": "failed", "failure_type": "failed_acceptance_criteria", "final_output": "FINAL ANSWER: 41",
           "data_source": "live"}
    ev = [{"dimension": "primary", "method": "numeric", "details": {"extracted": 41, "expected": 42}}]
    c = classify(run, traces, ev, task, EIGHT)
    assert c.failure_type == "agent_communication_failure" and c.source == "communication"
    assert "Builder 1" in c.observed[0] and c.agent_role == "reviewer"


def test_wrong_number_is_incorrect_reasoning_and_unparseable_is_invalid_format():
    task = {"eval_method": "numeric", "eval_config": {"value": 42}}
    run = {"status": "failed", "failure_type": "failed_acceptance_criteria", "final_output": "FINAL ANSWER: 7",
           "data_source": "live"}
    ev = [{"dimension": "primary", "method": "numeric", "details": {"extracted": 7, "expected": 42}}]
    c = classify(run, [_trace("executor", 0, output="FINAL ANSWER: 7")], ev, task, BUILTINS["single"][1])
    assert c.failure_type == "incorrect_reasoning" and "answered 7" in c.observed[0]

    run2 = {**run, "failure_type": "invalid_output_format", "final_output": "no number here"}
    ev2 = [{"dimension": "primary", "method": "numeric", "details": {"extracted": "no number here"}}]
    c2 = classify(run2, [_trace("executor", 0, output="no number here")], ev2, task, BUILTINS["single"][1])
    assert c2.failure_type == "invalid_output_format"
    assert any("FINAL ANSWER" in o for o in c2.observed)


def test_truncated_reasoning_is_incomplete_task_at_the_failing_agent():
    log = [{"attempt": 1, "outcome": "empty", "finish_reason": "length", "output_tokens": 400, "reasoning_tokens": 400}]
    traces = [_trace("manager", 0), _trace("architect", 1),
              _trace("checker_logic", 3, status="failed", failure_type="incomplete_task", error="Hit the limit",
                     attempt_log=log)]
    run = {"status": "failed", "failure_type": "incomplete_task", "data_source": "live"}
    c = classify(run, traces, [], {"eval_method": "numeric"}, EIGHT)
    assert c.failure_type == "incomplete_task" and c.agent_role == "checker_logic"
    assert "stage 4" in c.location and "hidden reasoning" in c.probable_cause
    assert any("later agent" in o for o in c.observed)


def test_judge_scores_pick_the_lowest_problem_area():
    ev = [{"dimension": "primary", "method": "judge", "evaluator_model": "j",
           "details": {"scores": {"correctness": 4, "completeness": 4, "relevance": 5, "coherence": 5,
                                  "instruction_adherence": 4, "factual_consistency": 3, "hallucination": 1},
                       "reason": "invents a statistic"}}]
    run = {"status": "failed", "failure_type": "failed_acceptance_criteria", "final_output": "x", "data_source": "live"}
    c = classify(run, [_trace("executor", 0, output="x")], ev, {"eval_method": "judge"}, BUILTINS["single"][1])
    assert c.failure_type == "hallucination" and c.source == "judge"


def test_simulated_runs_say_so():
    c = classify({"status": "failed", "failure_type": "timeout", "data_source": "demo"}, [], [], {}, None)
    assert c.failure_type == "timeout" and "Simulated" in c.observed[0]


# ---------------------------------------------------------------- custom workflows in the runner


async def test_conditional_agent_is_skipped_and_downstream_still_runs():
    spec = {
        "roles": [
            {"name": "executor", "title": "Executor", "system": "solve", "depends_on": []},
            {"name": "checker", "title": "Checker", "system": "check", "depends_on": ["executor"]},
            {"name": "fixer", "title": "Fixer", "system": "fix", "depends_on": ["checker"],
             "condition": {"type": "if_contains", "role": "checker", "text": "FAIL"}},
            {"name": "reviewer", "title": "Reviewer", "system": "final", "depends_on": ["executor", "fixer"]},
        ],
        "final_role": "reviewer",
    }
    spec["stages"] = stages_from_graph(spec["roles"])
    assert validate_spec(spec) == []

    def respond(req):
        return "PASS" if req.system_prompt == "check" else "FINAL ANSWER: 1"

    r = await run_architecture(spec, "t", MockProvider(respond), "m")
    assert r.status == "completed"
    fixer = next(s for s in r.steps if s.role == "fixer")
    assert fixer.status == "skipped" and fixer.attempts == 0 and r.retries == 0
    reviewer = next(s for s in r.steps if s.role == "reviewer")
    assert "did not run" in reviewer.messages[1]["content"]
    assert all(s.finished_offset_ms >= s.started_offset_ms for s in r.steps)


async def test_per_agent_retry_limit_and_attempt_log(monkeypatch):
    import app.agents.runner as runner

    async def no_sleep(_):
        return None

    monkeypatch.setattr(runner.asyncio, "sleep", no_sleep)

    def respond(req):
        raise ProviderError("rate_limit", "429", retryable=True)

    spec = {"roles": [{"name": "executor", "title": "E", "system": "s", "depends_on": [], "max_retries": 1}],
            "stages": [["executor"]], "final_role": "executor"}
    r = await run_architecture(spec, "t", MockProvider(respond), "m", max_retries=5)
    step = r.steps[0]
    assert step.attempts == 2 and [a["outcome"] for a in step.attempt_log] == ["error", "error"]
    assert step.attempt_log[0]["retried"] and not step.attempt_log[1]["retried"]
    assert r.failure_type == "rate_limit"


async def test_per_agent_budget_fails_the_agent_that_overspends():
    spec = {"roles": [{"name": "executor", "title": "E", "system": "s", "depends_on": [], "budget_usd": 0.0001}],
            "stages": [["executor"]], "final_role": "executor"}
    r = await run_architecture(spec, "t", MockProvider(lambda req: "FINAL ANSWER: 1"), "m", cost_fn=lambda *a: 0.001)
    assert r.status == "failed" and r.failure_type == "budget_exhaustion" and "over its" in r.error
    ok = await run_architecture(spec, "t", MockProvider(lambda req: "FINAL ANSWER: 1"), "m", cost_fn=lambda *a: 0.00001)
    assert ok.status == "completed"


def test_workflow_validation_catches_cycles_conditions_and_unused_agents():
    with pytest.raises(ValueError, match="cycle"):
        stages_from_graph([{"name": "a", "depends_on": ["b"]}, {"name": "b", "depends_on": ["a"]}])
    roles = [{"name": "a", "system": "x", "depends_on": []},
             {"name": "b", "system": "x", "depends_on": [], "condition": {"type": "if_contains", "role": "a", "text": "y"}},
             {"name": "c", "system": "x", "depends_on": ["b"]}]
    spec = {"roles": roles, "stages": stages_from_graph(roles), "final_role": "c"}
    problems = validate_spec(spec)
    assert any("condition must check an agent it depends on" in p for p in problems)
    assert any("a's output isn't used" in p for p in problems)


def test_saving_a_workflow_derives_stages_and_versions(client):
    spec = {"roles": [{"name": "plan", "title": "Plan", "system": "plan it", "depends_on": []},
                      {"name": "a", "title": "A", "system": "do", "depends_on": ["plan"]},
                      {"name": "b", "title": "B", "system": "do", "depends_on": ["plan"], "max_retries": 1},
                      {"name": "final", "title": "F", "system": "FINAL ANSWER", "depends_on": ["a", "b"]}],
            "final_role": "final"}
    v = client.post("/api/agent-configs/validate", json={"name": "w", "spec": spec}).json()
    assert v["valid"] and v["stages"] == [["plan"], ["a", "b"], ["final"]]
    c1 = client.post("/api/agent-configs", json={"name": "Workflow X", "spec": spec}).json()
    c2 = client.post("/api/agent-configs", json={"name": "Workflow X", "spec": spec}).json()
    assert c1["architecture"] == "custom" and (c1["version"], c2["version"]) == (1, 2)
    assert c1["spec"]["stages"] == [["plan"], ["a", "b"], ["final"]]


# ---------------------------------------------------------------- end to end on the API


async def _run_local_experiment(client):
    tasks, cfgs = ids(client)
    exp = client.post("/api/experiments", json=body(tasks, cfgs)).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    return exp, tasks, cfgs


async def test_failed_run_has_trace_and_classification(client):
    exp, tasks, cfgs = await _run_local_experiment(client)
    failed = client.get(f"/api/traces?source=live&status=failed&experiment_id={exp['id']}").json()
    assert failed["total"] == 4  # BD-02 fails on both arms, both repetitions
    d = client.get(f"/api/runs/{failed['items'][0]['id']}").json()
    a = d["analysis"]
    assert a["failure_type"] == "incorrect_reasoning" and a["observed"] and a["corrective_action"]
    assert d["traces"] and all(t["started_offset_ms"] is not None for t in d["traces"])
    assert d["traces"][0]["attempt_log"][0]["outcome"] == "ok"
    f = client.get(f"/api/failures?source=live&experiment_id={exp['id']}").json()
    assert f["failed"] == 4 and f["by_type"][0]["type"] == "incorrect_reasoning"
    assert client.get("/api/traces?source=live&q=BD-02").json()["total"] == 4


async def test_ai_explanation_is_stored_apart_and_replay_creates_a_draft(client, mock_provider):
    exp, tasks, cfgs = await _run_local_experiment(client)
    rid = client.get(f"/api/traces?source=live&status=failed&experiment_id={exp['id']}").json()["items"][0]["id"]
    before = client.get(f"/api/runs/{rid}").json()["analysis"]
    r = client.post(f"/api/runs/{rid}/explain").json()
    assert r["ai_explanation"] and r["local"] is True
    after = client.get(f"/api/runs/{rid}").json()["analysis"]
    assert after["observed"] == before["observed"] and after["ai_explanation"] == r["ai_explanation"]

    rep = client.post(f"/api/runs/{rid}/replay", json={"agent_configuration_id": cfgs["two"], "max_tokens": 900})
    assert rep.status_code == 200, rep.text
    e = rep.json()
    assert e["status"] == "draft" and e["config"]["replay_of_run"] == rid
    assert e["config"]["task_ids"] == [tasks["BD-02"]] and e["config"]["params"]["max_tokens"] == 900
    assert any("architecture" in c for c in e["config"]["replay_changes"])


async def test_comparison_includes_tests_and_extra_intervals(client):
    exp, _, _ = await _run_local_experiment(client)
    cmp = client.get(f"/api/experiments/{exp['id']}/comparison").json()
    eight = next(a for a in cmp["arms"] if not a["is_baseline"])
    assert eight["tests"]["success"]["verdict"] == "insufficient sample"
    assert "McNemar" in cmp["method"] and "permutation" in cmp["method"]
    assert "latency_p50_ci" in eight and "cost_per_success_ci" in eight


async def test_financial_model_labels_and_handles_zero_denominators(client):
    exp, _, _ = await _run_local_experiment(client)
    e = client.get(f"/api/experiments/{exp['id']}").json()
    base_arm, cand_arm = e["arms"][0]["id"], e["arms"][1]["id"]
    m = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": cand_arm,
                                                "baseline_arm_id": base_arm,
                                                "assumptions": {"implementation_cost": 0, "hardware_cost": 0}}).json()
    res = m["result"]
    assert res["roi_pct"] is None and "investment is $0" in res["reasons"]["roi_pct"]
    assert m["kinds"]["monthly_savings"] == "projected" and m["kinds"]["cost_per_attempt"] == "measured"
    assert {a["key"] for a in m["assumptions"]} >= {"monthly_volume", "human_hourly_cost", "gpu_utilization"}
    assert len(m["scale"]) == 4 and set(m["scenarios"]) == {"conservative", "base", "optimistic"}
    # Local models: no API fee, but electricity is modeled.
    assert res["parts_candidate"]["api"] == 0 and res["parts_candidate"]["electricity"] >= 0

    manual = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": cand_arm,
                                                     "baseline_arm_id": None,
                                                     "assumptions": {"hardware_cost": 3000, "monthly_volume": 1000}}).json()
    r = manual["result"]
    assert manual["baseline"]["manual"] and r["investment"] == 8000
    # Hardware is investment, never also monthly cost: candidate opex has no hardware term.
    parts = r["parts_candidate"]
    expected = 1000 * sum(v for k, v in parts.items() if k in ("api", "evaluation", "human_review",
                                                                  "failure_handling", "electricity"))
    assert r["monthly_opex_candidate"] == pytest.approx(expected)
    mc1 = manual["monte_carlo"]
    mc2 = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": cand_arm,
                                                  "assumptions": {"hardware_cost": 3000, "monthly_volume": 1000}}).json()["monte_carlo"]
    assert mc1["monthly_savings"]["p50"] == mc2["monthly_savings"]["p50"]  # seeded
    bad = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": cand_arm,
                                                  "assumptions": {"review_share": 5}})
    assert bad.status_code == 422


async def test_unpriced_model_costs_are_not_defined(client):
    from app.finance import ArmMeasure, compute, defaults

    m = ArmMeasure(1, "x", "anthropic", "m", "single", 1, False, 10, 5, 0.5, None, None, [], 100, 50, 0, 0, 1.0, 0.0,
                   None, None, False, {})
    r = compute(None, m, defaults())
    assert r["monthly_opex_candidate"] is None and r["monthly_savings"] is None and r["roi_pct"] is None


async def test_report_exports_in_every_format(client):
    exp, _, _ = await _run_local_experiment(client)
    rep = client.post("/api/reports", json={"experiment_id": exp["id"], "business_problem": "Cut support cost"}).json()
    sections = rep["content"]["sections"]
    assert [s["title"] for s in sections][:3] == ["Executive summary", "Business problem", "Experiment hypothesis"]
    assert len(sections) == 13 and sections[1]["paragraphs"] == ["Cut support cost"]
    pdf = client.get(f"/api/reports/{rep['id']}/export?format=pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    xlsx = client.get(f"/api/reports/{rep['id']}/export?format=xlsx")
    assert xlsx.content[:2] == b"PK"
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx.content))
    assert "Summary" in wb.sheetnames and len(wb.sheetnames) > 3
    rows = list(csv.reader(io.StringIO(client.get(f"/api/reports/{rep['id']}/export?format=csv").content.decode("utf-8-sig"))))
    assert rows[0][0] == "Report" and any(r and r[0] == "Statistical analysis" for r in rows)
    j = json.loads(client.get(f"/api/reports/{rep['id']}/export?format=json").content)
    assert len(j["sections"]) == 13
    assert client.get(f"/api/reports/{rep['id']}/export?format=docx").status_code == 422
    assert client.get("/api/summary?source=live").json()["sections"][0]["key"] == "executive_summary"


async def test_broken_judge_is_grading_failed_and_can_be_regraded(client, monkeypatch):
    """A judge that returns nothing must not count against the model under test."""
    import app.evaluation.judge as judge_mod
    from app.providers import set_override

    from app.config import get_settings

    tasks, cfgs = ids(client)
    judge_task = next(t for t in client.get("/api/datasets/1/tasks").json() if t["eval_method"] == "judge")
    calls = {"n": 0}

    def broken_judge(req):
        if req.system_prompt == judge_mod.JUDGE_SYSTEM:
            calls["n"] += 1
            if calls["n"] == 1:
                return ""
            return ('{"scores": {"correctness": 5, "completeness": 5, "relevance": 5, "coherence": 5, '
                    '"instruction_adherence": 5, "factual_consistency": 5, "hallucination": 5}, '
                    '"passes_acceptance": true, "reason": "ok"}')
        return "FINAL ANSWER: an answer"

    set_override("lmstudio", MockProvider(broken_judge))
    b = body(tasks, cfgs, task_ids=[judge_task["id"]], repetitions=1)
    b["arms"] = b["arms"][:1]
    b["judge_model"] = "judge-model"
    exp = client.post("/api/experiments", json=b).json()
    client.post(f"/api/experiments/{exp['id']}/start", json={})
    await execute_experiment(exp["id"])
    run = client.get(f"/api/experiments/{exp['id']}/runs").json()[0]
    assert run["grading_confidence"] == "grading_failed" and run["failure_type"] == "tool_execution_failure"
    cmp = client.get(f"/api/experiments/{exp['id']}/comparison").json()["arms"][0]
    assert cmp["success_rate"] is None and cmp["low_confidence_runs"] == 1
    r = client.post(f"/api/runs/{run['id']}/regrade").json()
    assert r["status"] == "succeeded" and r["grading_confidence"] != "grading_failed"
    assert client.post(f"/api/runs/{run['id'] + 999}/regrade").status_code == 404


async def test_scenarios_are_ordered_conservative_to_optimistic(client):
    exp, _, _ = await _run_local_experiment(client)
    e = client.get(f"/api/experiments/{exp['id']}").json()
    m = client.post("/api/finance/model", json={"experiment_id": exp["id"], "candidate_arm_id": e["arms"][1]["id"],
                                                "baseline_arm_id": e["arms"][0]["id"], "assumptions": {}}).json()
    sc = m["scenarios"]
    assert sc["conservative"]["monthly_savings"] <= sc["base"]["monthly_savings"] <= sc["optimistic"]["monthly_savings"]
