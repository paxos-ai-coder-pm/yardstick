"""Phase 3: importers, optimization engine, routing, autonomous loop and rollback."""

import json
import os
import sys
from pathlib import Path

import pytest

from app.db import session_scope
from app.experiments.executor import execute_experiment
from app.importers import import_9to5, import_lolo
from app.models import BenchmarkTask, Experiment, ExperimentRun
from app.providers import set_override
from app.providers.mock import MockProvider

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fingerprint import fingerprint  # noqa: E402


def _queue(experiment_id: int) -> None:
    """Mark a draft queued, as Start does, without Start's estimate and confirmation."""
    with session_scope() as s:
        s.get(Experiment, experiment_id).status = "queued"

# ---------------------------------------------------------------- fixtures: small copies of each format


def _jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n", encoding="utf-8")


@pytest.fixture
def lolo_dir(tmp_path):
    root = tmp_path / "loop_agent"
    p = root / "projects" / "demo-app"
    _jsonl(p / "experiments.jsonl", [
        {"id": 1, "timestamp": "2026-10-03T20:27:02Z", "hypothesis": "Build v1", "files_changed": ["app.py"],
         "metric": 90.0, "best_so_far": 90.0, "decision": "kept", "duration_seconds": 3.5, "tests_passed": 9,
         "tests_total": 10, "commit": "abc1234", "notes": "First version"},
        {"id": 2, "timestamp": "2026-10-03T21:00:00Z", "hypothesis": "Add caching", "files_changed": ["app.py"],
         "metric": 80.0, "best_so_far": 90.0, "decision": "discarded", "duration_seconds": 4.0, "tests_passed": 8,
         "tests_total": 10, "commit": "def5678", "notes": "Two checks broke, so it was reverted"},
        "not json at all",
    ])
    (p / "metric.json").write_text(json.dumps({"name": "quality score", "direction": "higher",
                                               "unit": "% of checks passing"}), encoding="utf-8")
    (p / "runner_state.json").write_text(json.dumps({"model_used": "claude-opus-5-5", "sessions": [
        {"label": "exp_001_baseline", "seconds": 100.0, "exit": 0, "cost_usd": 1.5, "turns": 10},
        {"label": "exp_002", "seconds": 5.0, "exit": 1, "cost_usd": 0, "turns": 1},
        {"label": "exp_002", "seconds": 60.0, "exit": 0, "cost_usd": 0.75, "turns": 8}]}), encoding="utf-8")
    _jsonl(p / "sessions" / "exp_001_baseline.jsonl", [
        {"type": "system"},
        {"type": "result", "total_cost_usd": 1.5, "modelUsage": {"claude-opus-5-5": {
            "inputTokens": 100, "outputTokens": 2000, "cacheReadInputTokens": 50000, "cacheCreationInputTokens": 900}}}])
    return root


@pytest.fixture
def nine_dir(tmp_path):
    root = tmp_path / "studio"
    team = root / ".claude" / "team"
    team.mkdir(parents=True)
    (team / "history.json").write_text(json.dumps([
        {"id": "job-a", "project": "tic-tac-toe", "title": "Tic tac toe", "task": "Build tic tac toe", "status": "finished",
         "startedAt": 1792022390838, "endedAt": 1792023046520, "attempts": 1, "activeMs": 527552, "taskCount": 8,
         "summary": "Built and approved"},
        {"id": "job-b", "project": "wordle", "title": "Wordle", "task": "Build wordle", "status": "failed",
         "startedAt": 1793944481643, "endedAt": 1793946416329, "attempts": 2, "activeMs": 1915206,
         "error": "The team lead stopped early (board still at BUILD, 5/11 tasks done)."}]), encoding="utf-8")
    msg = lambda mid, model, inp, out, ts, **kw: {"type": "assistant", "timestamp": ts, **kw,  # noqa: E731
                                                 "message": {"id": mid, "model": model, "usage": {
                                                     "input_tokens": inp, "cache_read_input_tokens": 0,
                                                     "cache_creation_input_tokens": 0, "output_tokens": out}}}
    _jsonl(team / "runs" / "job-a.jsonl", [
        msg("m1", "claude-opus-5-5", 1000, 10, "2026-10-15T00:00:00Z"),
        {"type": "system", "subtype": "task_started", "tool_use_id": "t1", "subagent_type": "architect", "prompt": "Plan it"},
        msg("m2", "claude-opus-5-5", 500, 5, "2026-10-15T00:01:00Z", subagent_type="architect", parent_tool_use_id="t1"),
        msg("m2", "claude-opus-5-5", 500, 9, "2026-10-15T00:01:05Z", subagent_type="architect", parent_tool_use_id="t1"),
        {"type": "system", "subtype": "task_notification", "tool_use_id": "t1", "status": "completed",
         "summary": "Plan ready", "usage": {"total_tokens": 3000, "tool_uses": 4, "duration_ms": 65000}},
        "Background tasks still running after 600s; terminating.",
        {"type": "result", "total_cost_usd": 2.4, "modelUsage": {"claude-opus-5-5": {
            "inputTokens": 1500, "outputTokens": 3000, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0}}}])
    return root


def test_importers_read_without_writing_and_mark_subscription_cost(lolo_dir, nine_dir, client):
    before = (fingerprint(str(lolo_dir)), fingerprint(str(nine_dir)))
    with session_scope() as db:
        a = import_lolo(db, lolo_dir)
        b = import_9to5(db, nine_dir)
    assert a["runs"] == 2 and a["skipped_lines"] == 1 and b["runs"] == 2 and b["skipped_lines"] == 1
    assert (fingerprint(str(lolo_dir)), fingerprint(str(nine_dir))) == before

    with session_scope() as db:
        runs = db.query(ExperimentRun).filter(ExperimentRun.data_source == "imported").all()
        assert len(runs) == 4
        assert all(r.cost_usd is None and r.cost_basis == "subscription" for r in runs)  # never $0
        lolo = {r.external_id: r for r in runs if r.source_system == "lolo"}
        kept, disc = lolo["lolo:demo-app:1"], lolo["lolo:demo-app:2"]
        assert kept.success and kept.quality_score == 0.9 and kept.reported_cost_usd == 1.5
        assert kept.input_tokens == 51000 and kept.output_tokens == 2000
        assert not disc.success and disc.retries == 1 and disc.reported_cost_usd == 0.75
        assert disc.extra["decision"] == "discarded" and disc.extra["tests_passed"] == 8
        nine = {r.external_id: r for r in runs if r.source_system == "9to5"}
        a_run = nine["9to5:job-a"]
        assert a_run.success and a_run.input_tokens == 1500 and a_run.reported_cost_usd == 2.4
        arch = next(t for t in a_run.traces if t.agent_role == "architect")
        assert arch.input_tokens == 500 and arch.latency_ms == 65000  # streamed message counted once
        b_run = nine["9to5:job-b"]
        assert not b_run.success and b_run.failure_type == "incomplete_task" and b_run.retries == 1

    # Idempotent: importing again doesn't duplicate.
    with session_scope() as db:
        import_lolo(db, lolo_dir)
    with session_scope() as db:
        assert db.query(ExperimentRun).filter(ExperimentRun.data_source == "imported").count() == 4


def test_imported_runs_show_in_dashboards_with_source_labels(lolo_dir, nine_dir, client):
    assert client.post("/api/imports/lolo", json={"path": str(lolo_dir)}).status_code == 200
    assert client.post("/api/imports/9to5", json={"path": str(nine_dir)}).status_code == 200
    d = client.get("/api/dashboard?source=imported").json()
    assert d["kpis"]["attempted"] == 4 and d["source"] == "imported"
    assert d["kpis"]["cost_basis"] == "subscription"
    assert {r["model"] for r in d["leaderboard"]} == {"claude (subscription)"}
    t = client.get("/api/traces?source=imported").json()
    assert {i["source_system"] for i in t["items"]} == {"lolo", "9to5"}
    assert all(i["cost_basis"] == "subscription" for i in t["items"])
    # Imported data never leaks into live or demo views.
    assert client.get("/api/traces?source=live").json()["total"] == 0
    f = client.get("/api/failures?source=imported").json()
    assert f["failed"] == 2
    exps = client.get("/api/experiments?source=imported").json()
    assert {e["source_system"] for e in exps} == {"lolo", "9to5"}
    assert client.post(f"/api/experiments/{exps[0]['id']}/start", json={}).status_code == 400
    # Imported rosters and work items aren't offered for new experiments.
    assert all(c["architecture"] not in ("lolo", "9to5") for c in client.get("/api/agent-configs").json())
    assert all(ds["source"] != "import" for ds in client.get("/api/datasets").json())
    status = client.get("/api/imports").json()
    assert {s["name"] for s in status} == {"LoLo", "9to5"}
    assert client.post("/api/imports/lolo", json={"path": "/nowhere"}).status_code == 400


# ---------------------------------------------------------------- optimizer, routing, autonomous


def _answer_by_reference():
    """Answers each task with its reference answer, so success is decided by the task, not the mock."""
    with session_scope() as db:
        refs = {t.description: t.reference_answer for t in db.query(BenchmarkTask).all()}

    def respond(req):
        for desc, ref in refs.items():
            if desc and desc in req.user_prompt:
                return ref if "FINAL ANSWER" in ref or "```" in ref else f"FINAL ANSWER: {ref}"
        return "FINAL ANSWER: 0"

    return respond


DETERMINISTIC = {"numeric", "exact_match", "json_schema", "sql_result", "contains_all"}


@pytest.fixture
def paid_mock(client):
    """DeepSeek, priced and answering correctly, without calling the real API."""
    p = MockProvider(_answer_by_reference())
    set_override("deepseek", p)
    yield p
    set_override("deepseek", None)


def _ids(client):
    tasks = client.get("/api/datasets/1/tasks").json()
    cfgs = {c["architecture"]: c["id"] for c in client.get("/api/agent-configs").json() if c["builtin"]}
    dev = [t["id"] for t in tasks if t["split"] == "dev" and t["eval_method"] in DETERMINISTIC]
    return tasks, cfgs, dev


async def test_optimizer_recommends_fewer_agents_with_evidence(client, paid_mock):
    tasks, cfgs, dev = _ids(client)
    assert len(dev) >= 10
    body = {"name": "opt", "dataset_id": 1, "task_ids": dev, "repetitions": 1, "concurrency": 4,
            "arms": [{"agent_configuration_id": cfgs["eight"], "provider_key": "deepseek", "model_id": "deepseek-flash",
                      "is_baseline": True},
                     {"agent_configuration_id": cfgs["single"], "provider_key": "deepseek", "model_id": "deepseek-flash"}],
            "params": {"max_tokens": 600}}
    e = client.post("/api/experiments", json=body).json()
    _queue(e["id"])  # skip Start's estimate: the scripted provider has no real cost
    await execute_experiment(e["id"])
    a = client.post("/api/optimizer/analyze", json={
        "source": "live", "constraints": {"min_success_rate": 0.8}, "objective": "min_cost",
        "current": {"agent_configuration_id": cfgs["eight"], "provider_key": "deepseek", "model_id": "deepseek-flash"}}).json()
    assert a["feasible_count"] == 2 and a["best"]["architecture"] == "single"
    rec = next(r for r in a["recommendations"] if r["strategy"] == "reduce_agents")
    for field in ("current_configuration", "recommended_configuration", "evidence", "expected_cost_reduction_pct",
                  "expected_quality_impact", "expected_latency_impact", "sample_size", "uncertainty", "risks",
                  "validation_experiment"):
        assert rec[field] not in (None, ""), field
    assert rec["expected_cost_reduction_pct"] > 50 and rec["sample_size"] == len(dev)
    assert "predicted" in rec and rec["evidence"]["cost_change"]["ci"]
    assert all(s["reason"] or s["fired"] for s in a["strategies"])

    recs = client.get("/api/recommendations?source=live").json()
    assert recs and all(r["status"] == "open" for r in recs)
    v = client.post(f"/api/recommendations/{recs[0]['id']}/validate", json={})
    assert v.status_code == 200 and v.json()["config"]["split"] == "holdout"
    assert client.get("/api/recommendations?source=live").json()[0]["status"] == "validating"

    b = client.get(f"/api/experiments/{e['id']}/bottlenecks").json()
    assert b["agents"] and b["findings"]

    # Impossible constraints: nothing feasible, and the limiting factor is named. A new analysis replaces
    # open recommendations but keeps the one being validated.
    a2 = client.post("/api/optimizer/analyze", json={"source": "live", "constraints": {"max_cost_per_success_usd": 1e-9}}).json()
    assert a2["feasible_count"] == 0 and any("Maximum cost per successful task" in x for x in a2["limiting_factors"])
    assert [r["status"] for r in client.get("/api/recommendations?source=live").json()] == ["validating"]


async def test_routed_configuration_runs_each_task_on_its_route(client, paid_mock):
    from app.optimizer import create_routed_config

    tasks, cfgs, dev = _ids(client)
    configs = {c["id"]: c for c in client.get("/api/agent-configs").json()}
    route = lambda cid: {"label": configs[cid]["name"], "agent_configuration_id": cid,  # noqa: E731
                         "provider_key": "deepseek", "model_id": "deepseek-flash", "spec": configs[cid]["spec"]}
    with session_scope() as db:
        cfg = create_routed_config(db, {"by": "difficulty", "routes": {"beginner": route(cfgs["single"])},
                                        "default": route(cfgs["two"])})
        cid = cfg.id
    e = client.post("/api/experiments", json={
        "name": "routed", "dataset_id": 1, "task_ids": dev, "repetitions": 1,
        "arms": [{"agent_configuration_id": cid, "provider_key": "routed", "model_id": "routed"}]})
    assert e.status_code == 200, e.text
    est = client.post("/api/experiments/estimate", json={
        "name": "routed", "dataset_id": 1, "task_ids": dev, "repetitions": 1,
        "arms": [{"agent_configuration_id": cid, "provider_key": "routed", "model_id": "routed"}]}).json()
    assert est["decision"] != "blocked" and est["cost_usd"] > 0
    _queue(e.json()["id"])
    await execute_experiment(e.json()["id"])
    by_task = {t["id"]: t for t in tasks}
    for r in client.get(f"/api/experiments/{e.json()['id']}/runs").json():
        d = client.get(f"/api/runs/{r['id']}").json()
        agents = len(d["traces"])
        assert agents == (1 if by_task[r["task_id"]]["difficulty"] == "beginner" else 2)
        assert r["extra"]["route"]


def _auto_body(cfgs, dev, **kw):
    b = {"name": "auto", "goal": {"metric": "cost_per_success", "target_pct": 30},
         "constraints": {"min_success_rate": 0.5},
         "baseline": {"agent_configuration_id": cfgs["eight"], "provider_key": "deepseek", "model_id": "deepseek-flash"},
         "agent_configuration_ids": [cfgs["single"], cfgs["two"]], "dev_task_ids": dev,
         "params": {"max_tokens": 600, "temperature": 0.2, "max_retries": 2, "timeout_s": 300},
         "max_spend_usd": 0.5, "max_iterations": 3, "patience": 2}
    b.update(kw)
    return b


async def test_autonomous_run_accepts_only_when_ci_clears_target_then_validates(client, paid_mock):
    from app.autonomous import execute

    tasks, cfgs, dev = _ids(client)
    r = client.post("/api/autonomous", json=_auto_body(cfgs, dev)).json()
    assert r["status"] == "draft" and r["estimate"]["worst_case_usd"] > 0
    s = client.post(f"/api/autonomous/{r['id']}/start", json={})
    assert s.status_code == 200 and s.json()["status"] == "queued"
    await execute(r["id"])
    d = client.get(f"/api/autonomous/{r['id']}").json()
    cands = [i for i in d["iterations"] if i["kind"] == "candidate"]
    first = cands[0]
    assert first["status"] == "accepted", first.get("decision_reason")
    assert first["improvement"]["ci"][0] >= 30  # the CI clears the target
    assert d["current_version"] == 2 and len(d["versions"]) == 2
    assert "Objective achieved" in d["stop_reason"]
    assert d["holdout"]["status"] in ("passed", "failed")
    if d["holdout"]["status"] == "failed":
        assert d["current_version"] == 1 and d["holdout"]["rolled_back"]
    assert d["spent_usd"] <= 0.5

    # Manual rollback to any accepted version.
    rb = client.post(f"/api/autonomous/{r['id']}/rollback", json={"version": 1}).json()
    assert rb["current_version"] == 1 and rb["iterations"][-1]["kind"] == "rollback"
    assert client.post(f"/api/autonomous/{r['id']}/rollback", json={"version": 9}).status_code == 404


async def test_autonomous_run_rejects_when_ci_misses_target(client, paid_mock):
    from app.autonomous import execute

    tasks, cfgs, dev = _ids(client)
    body = _auto_body(cfgs, dev, goal={"metric": "cost_per_success", "target_pct": 99.9}, max_iterations=2)
    r = client.post("/api/autonomous", json=body).json()
    client.post(f"/api/autonomous/{r['id']}/start", json={})
    await execute(r["id"])
    d = client.get(f"/api/autonomous/{r['id']}").json()
    cands = [i for i in d["iterations"] if i["kind"] == "candidate"]
    assert cands and all(i["status"] == "rejected" for i in cands)
    assert "doesn't clear" in cands[0]["decision_reason"]
    assert d["current_version"] == 1 and d["holdout"]["status"] == "skipped"


async def test_autonomous_run_respects_spend_limit_and_confirmation(client, paid_mock):
    tasks, cfgs, dev = _ids(client)
    r = client.post("/api/autonomous", json=_auto_body(cfgs, dev, max_spend_usd=0.0001)).json()
    assert client.post(f"/api/autonomous/{r['id']}/start", json={}).status_code == 409  # baseline alone exceeds it
    big = client.post("/api/autonomous", json=_auto_body(cfgs, dev, max_spend_usd=5)).json()
    resp = client.post(f"/api/autonomous/{big['id']}/start", json={})
    assert resp.status_code == 409 and resp.json()["detail"]["needs_confirmation"]
