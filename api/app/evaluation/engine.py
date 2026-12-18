"""Grades one run's output and decides success, quality and grading confidence."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..agents.runner import task_text
from ..models import BenchmarkTask
from . import judge as judge_mod
from .graders import DETERMINISTIC, GradeResult
from .sandbox import unit_tests
from .semantic import embedding_similarity


@dataclass
class Grading:
    primary: GradeResult
    extras: list[tuple[str, float | None]] = field(default_factory=list)  # (dimension, score)
    confidence: str = "deterministic"
    judge_model: str | None = None
    judge_tokens: tuple[int, int] = (0, 0)
    judge_scores: dict = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.primary.passed

    @property
    def quality(self) -> float:
        return self.primary.score


async def grade(
    task: BenchmarkTask,
    output: str,
    tested_model: str | set[str],  # the model under test, or every model that wrote part of the answer
    judge_cfg: dict | None,  # {provider, provider_key, model_id}
    use_embeddings: bool = True,
) -> Grading:
    method = task.eval_method
    if method == "unit_tests":
        primary = await unit_tests(output, task.eval_config)
    elif method in DETERMINISTIC:
        primary = DETERMINISTIC[method](output, task.eval_config)
    elif method == "judge":
        if not judge_cfg:
            primary = GradeResult("judge", 0.0, False, {"error": "No judge model configured"}, "tool_execution_failure")
            return Grading(primary, confidence="judge_low_confidence")
        primary, tin, tout = await judge_mod.judge(
            judge_cfg["provider"], judge_cfg["provider_key"], judge_cfg["model_id"], tested_model,
            task_text(task.description, task.input_data), task.reference_answer, task.acceptance_criteria, output,
            task.eval_config,
        )
        g = Grading(primary, confidence=primary.details.get("confidence", "judge_low_confidence"),
                    judge_model=judge_cfg["model_id"], judge_tokens=(tin, tout),
                    judge_scores=primary.details.get("scores", {}))
        if use_embeddings:
            g.extras.append(("embedding_similarity", await embedding_similarity(output, task.reference_answer)))
        return g
    else:
        primary = GradeResult(method, 0.0, False, {"error": f"Unknown evaluation method {method}"},
                              "tool_execution_failure")
    g = Grading(primary)
    if use_embeddings and method not in ("unit_tests", "sql_result"):
        g.extras.append(("embedding_similarity", await embedding_similarity(output, task.reference_answer)))
    return g
