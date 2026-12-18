import pytest

from app.agents.architectures import BUILTINS, validate_spec
from app.agents.runner import BudgetExhausted, extract_final_answer, run_architecture
from app.providers import ProviderError
from app.providers.mock import MockProvider


async def test_eight_agents_run_in_stages_and_reviewer_answers():
    order = []

    def respond(req):
        order.append(req.system_prompt[:20])
        return "ok\nFINAL ANSWER: 42"

    events = []
    spec = BUILTINS["eight"][1]
    r = await run_architecture(spec, "What is 6 x 7?", MockProvider(respond), "m", on_event=events.append)
    assert r.status == "completed"
    assert [s.role for s in r.steps] == [n for stage in spec["stages"] for n in stage]
    assert extract_final_answer(r.final_output) == "42"
    assert {e["agent"] for e in events if e["type"] == "agent_done"} == {x["name"] for x in spec["roles"]}
    # The reviewer sees every builder and checker output.
    reviewer = r.steps[-1]
    assert "Builder 1" in reviewer.messages[1]["content"] and "Edge-Case Checker" in reviewer.messages[1]["content"]


async def test_failure_stops_later_stages_and_is_classified():
    def respond(req):
        if "work package A" in req.system_prompt:
            raise ProviderError("context_overflow", "too long")
        return "fine"

    r = await run_architecture(BUILTINS["eight"][1], "t", MockProvider(respond), "m", max_retries=0)
    assert r.status == "failed" and r.failure_type == "context_overflow"
    assert "reviewer" not in [s.role for s in r.steps]


async def test_retryable_errors_are_retried(monkeypatch):
    import app.agents.runner as runner

    async def no_sleep(_):
        return None

    monkeypatch.setattr(runner.asyncio, "sleep", no_sleep)
    calls = {"n": 0}

    def respond(req):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderError("rate_limit", "429", retryable=True)
        return "FINAL ANSWER: 1"

    r = await run_architecture(BUILTINS["single"][1], "t", MockProvider(respond), "m", max_retries=2)
    assert r.status == "completed" and r.retries == 1


async def test_budget_check_stops_the_run():
    async def broke(model, est_in, max_out):
        raise BudgetExhausted("cap reached")

    r = await run_architecture(BUILTINS["two"][1], "t", MockProvider(), "m", budget_check=broke)
    assert r.status == "budget_exhausted" and r.failure_type == "budget_exhaustion"


async def test_unknown_price_makes_cost_unknown_not_zero():
    r = await run_architecture(BUILTINS["single"][1], "t", MockProvider(), "m", cost_fn=lambda *a: None)
    assert r.cost_usd is None


def test_builtin_specs_are_valid_and_custom_validation_catches_errors():
    for _, spec in BUILTINS.values():
        assert validate_spec(spec) == []
    bad = {"roles": [{"name": "a", "depends_on": ["b"]}, {"name": "b", "depends_on": []}],
           "stages": [["a"], ["b"]], "final_role": "a"}
    assert any("depends on b" in p for p in validate_spec(bad))


@pytest.mark.parametrize("text,expected", [("x\nFINAL ANSWER: 5", "5"), ("no marker", "no marker"),
                                           ("FINAL ANSWER: 1\nmore\nfinal answer: 2", "2")])
def test_extract_final_answer(text, expected):
    assert extract_final_answer(text) == expected


async def test_reasoning_that_hits_the_limit_is_reported_as_incomplete():
    from app.providers.base import Completion

    class Truncating:
        async def complete(self, req):
            return Completion(text="", input_tokens=10, output_tokens=req.max_tokens, latency_ms=1, model=req.model,
                              reasoning_tokens=req.max_tokens, raw={"finish_reason": "length"})

    r = await run_architecture(BUILTINS["single"][1], "t", Truncating(), "m", max_tokens=400)
    assert r.status == "failed" and r.failure_type == "incomplete_task"
    assert "400-token output limit" in r.error and "hidden reasoning" in r.error
