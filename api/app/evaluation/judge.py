"""LLM-as-a-judge.

Rules from the spec:
- With a hosted provider (DeepSeek or Anthropic), the judge is a different model from the
  one under test.
- With LM Studio only, the judge is gpt-oss-20b; its scores are "local judge, low
  confidence" and are left out of headline metrics.
- If judge and model under test are the same, scores are "self-judged, low confidence".
- The judge never sees the reference answer inside the task prompt given to agents;
  it only sees it here, at grading time.
"""

from __future__ import annotations

import json
import math
import re

from ..providers import CompletionRequest, ProviderError
from .graders import GradeResult, word_count
from ..agents.runner import extract_final_answer

DIMENSIONS = [
    "correctness",
    "completeness",
    "relevance",
    "coherence",
    "instruction_adherence",
    "factual_consistency",
    "hallucination",
]

JUDGE_SYSTEM = (
    "You grade an AI's answer to a task. Score each dimension from 1 (very poor) to 5 (excellent). "
    "For 'hallucination', 5 means no invented facts. Use the reference answer and acceptance criteria as the "
    "standard. The answer you see is the text after the agent's 'FINAL ANSWER:' line; that marker was removed "
    "before grading, so never mark the answer down for lacking it. Reply with JSON only, no other text, in this shape: "
    '{"scores": {"correctness": n, "completeness": n, "relevance": n, "coherence": n, '
    '"instruction_adherence": n, "factual_consistency": n, "hallucination": n}, '
    '"passes_acceptance": true|false, "reason": "one sentence"}'
)


# Reasoning judges (deepseek-v4-pro) spend part of this on hidden reasoning before the JSON.
JUDGE_MAX_TOKENS = 4000


def confidence_label(judge_provider: str, judge_model: str, tested_model: str | set[str] | frozenset[str]) -> str:
    """tested_model is the model under test, or the set of every model that wrote part of the answer."""
    tested = {tested_model} if isinstance(tested_model, str) else set(tested_model)
    if judge_model in tested:
        return "self_judged"
    if judge_provider not in ("lmstudio", "custom", "mock"):
        # A different hosted model. If it's from the same provider as the model under test,
        # the details say so, because shared training can bias a judge.
        return "judge_independent"
    return "judge_low_confidence"


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        raise ValueError("judge returned no JSON")
    data = json.loads(m.group(0))
    if not isinstance(data, dict) or not isinstance(data.get("scores"), dict):
        raise ValueError("judge reply has no scores object")
    return data


def _score(v, dim: str) -> float:
    """A dimension score: a finite number from 1 to 5 (a quoted number like "4" is accepted).
    Booleans and anything out of range are not scores."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"{dim} score must be a number from 1 to 5, got {v!r}")
    f = float(v)  # ValueError for non-numeric text
    if not math.isfinite(f) or not 1 <= f <= 5:
        raise ValueError(f"{dim} score must be a number from 1 to 5, got {v!r}")
    return f


async def judge(
    provider,
    judge_provider_key: str,
    judge_model: str,
    tested_model: str,
    task_description: str,
    reference_answer: str,
    acceptance_criteria: str,
    output: str,
    cfg: dict,
    timeout_s: float = 600,
):
    """Returns (GradeResult, input_tokens, output_tokens)."""
    answer = extract_final_answer(output)
    prompt = (
        f"TASK\n{task_description}\n\nACCEPTANCE CRITERIA\n{acceptance_criteria}\n\n"
        f"REFERENCE ANSWER\n{reference_answer}\n\nANSWER TO GRADE\n{answer}"
    )
    label = confidence_label(judge_provider_key, judge_model, tested_model)
    try:
        c = await provider.complete(
            CompletionRequest(model=judge_model, system_prompt=JUDGE_SYSTEM, user_prompt=prompt,
                              temperature=0.0, max_tokens=JUDGE_MAX_TOKENS, timeout_s=timeout_s)
        )
    except ProviderError as e:
        return GradeResult("judge", 0.0, False, {"error": str(e), "confidence": label}, "tool_execution_failure"), 0, 0
    if not c.text.strip():
        why = (f"the judge used its {JUDGE_MAX_TOKENS}-token limit"
               + (f" ({c.reasoning_tokens} on hidden reasoning)" if c.reasoning_tokens else "") + " without replying"
               if (c.raw or {}).get("finish_reason") == "length" else "the judge returned an empty reply")
        return (GradeResult("judge", 0.0, False, {"error": f"Grading failed: {why}", "confidence": label},
                            "tool_execution_failure"), c.input_tokens, c.output_tokens)
    try:
        data = _parse(c.text)
        scores = {d: _score(data["scores"][d], d) for d in DIMENSIONS}
        if not isinstance(data.get("passes_acceptance"), bool):
            raise ValueError(f"passes_acceptance must be true or false, got {data.get('passes_acceptance')!r}")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return (
            GradeResult("judge", 0.0, False, {"error": f"Unreadable judge reply: {e}", "raw": c.text[:500],
                                              "confidence": label}, "tool_execution_failure"),
            c.input_tokens,
            c.output_tokens,
        )
    score = (sum(scores.values()) / len(scores) - 1) / 4  # map 1..5 to 0..1
    passed = data["passes_acceptance"] is True and score >= 0.6
    max_words = cfg.get("max_words")
    over = max_words is not None and word_count(output) > max_words
    if over:
        passed = False
    details = {"scores": scores, "reason": str(data.get("reason", ""))[:400], "confidence": label,
               "word_count": word_count(output), "max_words": max_words}
    return (GradeResult("judge", score, passed, details, None if passed else "failed_acceptance_criteria"),
            c.input_tokens, c.output_tokens)
