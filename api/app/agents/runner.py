"""Runs one task through an agent architecture, stage by stage.

Roles inside a stage run concurrently. Each role sees the task plus the outputs
of the roles it depends on. The runner reports every step through `on_event`
so the UI can draw the live graph, and returns a trace per agent.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ..providers import CompletionRequest, ProviderError


class BudgetExhausted(Exception):
    pass


@dataclass
class StepResult:
    role: str
    stage_index: int
    step_index: int
    model: str
    depends_on: list[str]
    messages: list[dict]
    status: str = "completed"
    output: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = 0.0
    latency_ms: float = 0.0
    attempts: int = 1
    error: str | None = None
    failure_type: str | None = None
    started_offset_ms: float = 0.0  # from the start of the run
    finished_offset_ms: float = 0.0
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    attempt_log: list[dict] = field(default_factory=list)  # one entry per provider call


@dataclass
class RunResult:
    steps: list[StepResult] = field(default_factory=list)
    final_output: str = ""
    status: str = "completed"  # completed | failed | budget_exhausted
    failure_type: str | None = None
    error: str | None = None
    latency_ms: float = 0.0
    retries: int = 0

    @property
    def input_tokens(self) -> int:
        return sum(s.input_tokens for s in self.steps)

    @property
    def output_tokens(self) -> int:
        return sum(s.output_tokens for s in self.steps)

    @property
    def cost_usd(self) -> float | None:
        costs = [s.cost_usd for s in self.steps]
        if any(c is None for c in costs):
            return None
        return float(sum(costs))  # type: ignore[arg-type]


EventFn = Callable[[dict], Awaitable[None] | None]
CostFn = Callable[..., float | None]  # (model, in_tokens, out_tokens, cached_in_tokens=0) -> usd
# (model, worst-case input tokens, max output tokens) -> a reservation with release(), or None.
# Raises BudgetExhausted when the call can't be afforded.
BudgetFn = Callable[[str, int, int], Awaitable[object | None]]


def role_setting(role: dict, key: str, default):
    """A role's own setting, or the run default when the role leaves it unset or cleared (None)."""
    v = role.get(key)
    return default if v is None else v


def task_text(description: str, input_data: str | None) -> str:
    """The task as agents, the estimate and the judge all see it: the description plus its input
    data. Built-in tasks already embed their data in the description, so it isn't repeated."""
    data = (input_data or "").strip()
    desc = description or ""
    if not data or data in desc:
        return desc
    return f"{desc.rstrip()}\n\nINPUT DATA\n{data}"


def build_task_prompt(task_text: str) -> str:
    return f"TASK\n{task_text.strip()}"


def compose_user_prompt(task_prompt: str, role: dict, outputs: dict[str, str], titles: dict[str, str]) -> str:
    parts = [task_prompt]
    for dep in role.get("depends_on", []):
        out = (outputs.get(dep) or "").strip() or "(no output: this agent did not run)"
        parts.append(f"--- Output from {titles.get(dep, dep)} ---\n{out}")
    return "\n\n".join(parts)


FINAL_RE = re.compile(r"FINAL ANSWER\s*:\s*", re.IGNORECASE)


def condition_met(cond: dict | None, outputs: dict[str, str]) -> bool:
    """Conditional execution for custom workflows.

    {"type": "always"} or None runs the agent. {"type": "if_contains", "role": r, "text": t}
    runs it only when role r's output contains t (case-insensitive); "if_not_contains" is
    the opposite."""
    if not cond or cond.get("type", "always") == "always":
        return True
    found = (cond.get("text") or "").lower() in (outputs.get(cond.get("role", ""), "") or "").lower()
    return found if cond["type"] == "if_contains" else not found


def extract_final_answer(text: str) -> str:
    """Text after the last 'FINAL ANSWER:' marker, or the whole reply if there is none."""
    matches = list(FINAL_RE.finditer(text or ""))
    if not matches:
        return (text or "").strip()
    return text[matches[-1].end():].strip()


async def _emit(on_event: EventFn | None, event: dict) -> None:
    if on_event is None:
        return
    res = on_event(event)
    if asyncio.iscoroutine(res):
        await res


async def run_architecture(
    spec: dict,
    task_text: str,
    provider,
    model: str,
    *,
    temperature: float = 0.2,
    max_tokens: int = 512,
    top_p: float | None = None,
    timeout_s: float = 300.0,
    max_retries: int = 2,
    max_calls: int = 40,
    cost_fn: CostFn | None = None,
    budget_check: BudgetFn | None = None,
    on_event: EventFn | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> RunResult:
    roles = {r["name"]: r for r in spec["roles"]}
    titles = {r["name"]: r.get("title", r["name"]) for r in spec["roles"]}
    task_prompt = build_task_prompt(task_text)
    outputs: dict[str, str] = {}
    result = RunResult()
    calls = 0
    step_counter = 0
    started = time.perf_counter()

    for name in roles:
        await _emit(on_event, {"type": "agent_status", "agent": name, "status": "waiting"})

    async def run_role(name: str, stage_index: int, step_index: int) -> StepResult:
        nonlocal calls
        role = roles[name]
        role_model = role.get("model") or model
        user = compose_user_prompt(task_prompt, role, outputs, titles)
        messages = [{"role": "system", "content": role["system"]}, {"role": "user", "content": user}]
        step = StepResult(name, stage_index, step_index, role_model, list(role.get("depends_on", [])), messages)
        step.started_offset_ms = (time.perf_counter() - started) * 1000
        if not condition_met(role.get("condition"), outputs):
            c = role["condition"]
            step.status = "skipped"
            step.error = None
            step.attempts = 0
            step.cost_usd = 0.0
            step.output = ""
            step.attempt_log.append({"skipped": True, "reason": f"Condition not met: {c.get('role')} output "
                                     f"{'does not contain' if c['type'] == 'if_contains' else 'contains'} \"{c.get('text')}\""})
            step.finished_offset_ms = step.started_offset_ms
            await _emit(on_event, {"type": "agent_done", "agent": name, "status": "skipped", "latency_ms": 0,
                                   "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "error": None,
                                   "output_preview": step.attempt_log[0]["reason"]})
            return step
        role_retries = int(role_setting(role, "max_retries", max_retries))
        role_max_tokens = int(role_setting(role, "max_tokens", max_tokens))
        role_budget = role.get("budget_usd")
        status = "planning" if name in ("planner", "manager", "architect") else (
            "reviewing" if "review" in name or "checker" in name or name == "tester" else "executing"
        )
        await _emit(on_event, {"type": "agent_status", "agent": name, "status": status})
        attempt = 0
        while True:
            attempt += 1
            if calls >= max_calls:
                step.status, step.failure_type = "failed", "infinite_loop"
                step.error = f"Call limit of {max_calls} reached"
                break
            if role_budget is not None and step.cost_usd is not None and step.cost_usd >= float(role_budget):
                step.status, step.failure_type = "failed", "budget_exhaustion"
                step.error = f"Agent budget of ${float(role_budget):.4f} reached"
                break
            reservation = None
            if budget_check:
                est_in = (len(role["system"]) + len(user)) // 3 + 50
                reservation = await budget_check(role_model, est_in, role_max_tokens)
            calls += 1
            call_started = (time.perf_counter() - started) * 1000
            try:
                c = await provider.complete(
                    CompletionRequest(
                        model=role_model,
                        system_prompt=role["system"],
                        user_prompt=user,
                        temperature=temperature,
                        max_tokens=role_max_tokens,
                        top_p=top_p,
                        timeout_s=timeout_s,
                    )
                )
                step.output = c.text
                step.input_tokens += c.input_tokens
                step.output_tokens += c.output_tokens
                step.cached_input_tokens += c.cached_input_tokens
                step.reasoning_tokens += c.reasoning_tokens
                step.latency_ms += c.latency_ms
                cost = cost_fn(role_model, c.input_tokens, c.output_tokens, c.cached_input_tokens) if cost_fn else 0.0
                step.cost_usd = None if (cost is None or step.cost_usd is None) else step.cost_usd + cost
                if not c.text.strip():
                    step.status, step.failure_type = "failed", "incomplete_task"
                    limit = role_max_tokens
                    if (c.raw or {}).get("finish_reason") == "length":
                        step.error = (f"Hit the {limit}-token output limit before writing an answer"
                                      + (f" ({c.reasoning_tokens} tokens went to hidden reasoning)" if c.reasoning_tokens else "")
                                      + ". Raise max tokens per agent call.")
                    else:
                        step.error = "Empty response"
                if (role_budget is not None and step.status != "failed" and step.cost_usd is not None
                        and step.cost_usd > float(role_budget)):
                    step.status, step.failure_type = "failed", "budget_exhaustion"
                    step.error = f"Agent spent ${step.cost_usd:.4f}, over its ${float(role_budget):.4f} budget"
                step.attempt_log.append({"attempt": attempt, "started_ms": round(call_started, 1),
                                         "latency_ms": round(c.latency_ms, 1), "input_tokens": c.input_tokens,
                                         "output_tokens": c.output_tokens, "reasoning_tokens": c.reasoning_tokens,
                                         "cached_input_tokens": c.cached_input_tokens, "cost_usd": cost,
                                         "finish_reason": (c.raw or {}).get("finish_reason"),
                                         "outcome": "ok" if c.text.strip() else "empty"})
                break
            except ProviderError as e:
                will_retry = e.retryable and attempt <= role_retries
                step.attempt_log.append({"attempt": attempt, "started_ms": round(call_started, 1),
                                         "outcome": "error", "failure_type": e.failure_type, "error": str(e)[:500],
                                         "retried": will_retry})
                if will_retry:
                    await _emit(on_event, {"type": "agent_status", "agent": name, "status": "retrying"})
                    await asyncio.sleep(min(2**attempt, 10))
                    continue
                step.status, step.failure_type, step.error = "failed", e.failure_type, str(e)
                break
            finally:
                # The actual cost is in the ledger by now (cost_fn records it), so the hold can go.
                if reservation is not None:
                    reservation.release()
        step.attempts = attempt
        step.finished_offset_ms = (time.perf_counter() - started) * 1000
        await _emit(
            on_event,
            {
                "type": "agent_done",
                "agent": name,
                "status": step.status,
                "latency_ms": step.latency_ms,
                "input_tokens": step.input_tokens,
                "output_tokens": step.output_tokens,
                "cost_usd": step.cost_usd,
                "error": step.error,
                "output_preview": step.output[:400],
            },
        )
        return step

    try:
        for stage_index, stage in enumerate(spec["stages"]):
            if should_stop and should_stop():
                result.status, result.failure_type, result.error = "failed", "cancelled", "Stopped by user"
                break
            for name in stage:
                for dep in roles[name].get("depends_on", []):
                    await _emit(on_event, {"type": "message", "from": dep, "to": name})
            indices = list(range(step_counter, step_counter + len(stage)))
            step_counter += len(stage)
            steps = await asyncio.gather(*(run_role(n, stage_index, i) for n, i in zip(stage, indices)))
            for s in steps:
                outputs[s.role] = s.output
                result.steps.append(s)
                result.retries += max(0, s.attempts - 1)  # skipped agents have 0 attempts
            failed = [s for s in steps if s.status == "failed"]
            if failed:
                f = failed[0]
                result.status = "failed"
                # The failing agent's own failure type. "dependency_failure" is reserved for an agent that
                # couldn't run because one it depends on failed, which stopping the run here prevents.
                result.failure_type = f.failure_type
                result.error = f"{titles[f.role]}: {f.error}"
                break
    except BudgetExhausted as e:
        result.status, result.failure_type, result.error = "budget_exhausted", "budget_exhaustion", str(e)

    result.latency_ms = (time.perf_counter() - started) * 1000
    final = next((s for s in result.steps if s.role == spec["final_role"]), None)
    if result.status == "completed" and final is not None and final.status == "skipped":
        result.status, result.failure_type = "failed", "incomplete_task"
        result.error = f"{titles[final.role]}: skipped by its condition, so the run has no final answer"
    if result.status == "completed":
        # Keep the full reply; graders extract the answer or code block they need.
        result.final_output = outputs.get(spec["final_role"], "")
    return result
