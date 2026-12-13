"""Built-in agent architectures.

An architecture spec is a dict:
    {
      "roles": [{"name", "title", "system", "depends_on": [...], "model": optional}],
      "stages": [["role", ...], ...],   # roles in one stage run in parallel
      "final_role": "role",             # whose output is graded
    }

The eight-agent roster copies 9to5 (AI-projects/vikrants-dev-studio): manager,
architect, two builders working in parallel, three checkers working in parallel,
and a reviewer. The reviewer also writes the final answer, because a benchmark
task needs one graded output.
"""

from __future__ import annotations

FINAL_RULE = (
    "End your reply with a line that starts with 'FINAL ANSWER:' followed by the "
    "answer in exactly the format the task asks for."
)
BRIEF = "Be concise: no more than 150 words unless the task needs code."


def _role(name, title, system, depends_on=()):
    return {"name": name, "title": title, "system": system, "depends_on": list(depends_on)}


SINGLE = {
    "roles": [_role("executor", "Executor", f"You solve the task directly. {BRIEF} {FINAL_RULE}")],
    "stages": [["executor"]],
    "final_role": "executor",
}

TWO = {
    "roles": [
        _role("executor", "Executor", f"You solve the task. {BRIEF} {FINAL_RULE}"),
        _role(
            "reviewer",
            "Reviewer",
            "You review the executor's answer against the task. Fix any mistake you find. "
            f"If it is correct, repeat it. {BRIEF} {FINAL_RULE}",
            ["executor"],
        ),
    ],
    "stages": [["executor"], ["reviewer"]],
    "final_role": "reviewer",
}

FOUR = {
    "roles": [
        _role("planner", "Planner", f"You write a short numbered plan for solving the task. Do not solve it. {BRIEF}"),
        _role("executor", "Executor", f"You follow the plan and solve the task. {BRIEF} {FINAL_RULE}", ["planner"]),
        _role(
            "tester",
            "Tester",
            "You check the executor's answer against the task's requirements and list concrete "
            f"problems, or say 'No problems found'. Do not rewrite the answer. {BRIEF}",
            ["executor"],
        ),
        _role(
            "reviewer",
            "Reviewer",
            "You read the executor's answer and the tester's findings, fix real problems, and "
            f"give the final answer. {BRIEF} {FINAL_RULE}",
            ["executor", "tester"],
        ),
    ],
    "stages": [["planner"], ["executor"], ["tester"], ["reviewer"]],
    "final_role": "reviewer",
}

EIGHT = {
    "roles": [
        _role(
            "manager",
            "Manager",
            "You are the team's manager. Restate the task as a short brief for the team: the goal, "
            f"the exact output format required, and anything easy to miss. Do not solve it. {BRIEF}",
        ),
        _role(
            "architect",
            "Architect",
            "You plan the work. Split it into two work packages, A and B, that do not overlap, "
            f"and say how the results combine into one answer. Do not solve it. {BRIEF}",
            ["manager"],
        ),
        _role(
            "builder_1",
            "Builder 1",
            f"You complete work package A from the architect's plan. {BRIEF}",
            ["manager", "architect"],
        ),
        _role(
            "builder_2",
            "Builder 2",
            f"You complete work package B from the architect's plan. {BRIEF}",
            ["manager", "architect"],
        ),
        _role(
            "checker_logic",
            "Logic Checker",
            "You check the builders' work for logic and calculation errors. List concrete problems "
            f"or say 'No problems found'. {BRIEF}",
            ["manager", "builder_1", "builder_2"],
        ),
        _role(
            "checker_flow",
            "Requirements Checker",
            "You check whether the builders' work, combined, fully answers the brief in the required "
            f"format. List gaps or say 'No problems found'. {BRIEF}",
            ["manager", "builder_1", "builder_2"],
        ),
        _role(
            "checker_edge",
            "Edge-Case Checker",
            "You check the builders' work for edge cases, invalid inputs and unsafe assumptions. "
            f"List concrete problems or say 'No problems found'. {BRIEF}",
            ["manager", "builder_1", "builder_2"],
        ),
        _role(
            "reviewer",
            "Reviewer",
            "You give the final verdict. Combine the builders' work, fix the real problems the "
            f"checkers found, and write the final answer. {BRIEF} {FINAL_RULE}",
            ["manager", "builder_1", "builder_2", "checker_logic", "checker_flow", "checker_edge"],
        ),
    ],
    "stages": [
        ["manager"],
        ["architect"],
        ["builder_1", "builder_2"],
        ["checker_logic", "checker_flow", "checker_edge"],
        ["reviewer"],
    ],
    "final_role": "reviewer",
}

BUILTINS = {
    "single": ("Single Agent", SINGLE),
    "two": ("Two Agents", TWO),
    "four": ("Four Agents", FOUR),
    "eight": ("Eight Agents (9to5 roster)", EIGHT),
}


def validate_spec(spec: dict) -> list[str]:
    """Return a list of problems with a custom architecture spec; empty if valid."""
    problems: list[str] = []
    roles = {r.get("name") for r in spec.get("roles", [])}
    if not roles:
        return ["Architecture has no agents."]
    staged: list[str] = [r for stage in spec.get("stages", []) for r in stage]
    if sorted(staged) != sorted(roles):
        problems.append("Every agent must appear in exactly one stage.")
    seen: set[str] = set()
    for stage in spec.get("stages", []):
        for name in stage:
            role = next((r for r in spec["roles"] if r.get("name") == name), None)
            if role is None:
                continue
            for dep in role.get("depends_on", []):
                if dep not in seen:
                    problems.append(f"{name} depends on {dep}, which has not run by that stage.")
        seen.update(stage)
    if spec.get("final_role") not in roles:
        problems.append("final_role must name one of the agents.")
    return problems
