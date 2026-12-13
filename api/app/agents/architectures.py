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


NAME_RE = __import__("re").compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_AGENTS = 16


def stages_from_graph(roles: list[dict]) -> list[list[str]]:
    """Topological levels: agents whose dependencies have all run share a stage and run in
    parallel; a chain of dependencies runs in sequence. Raises ValueError on a cycle."""
    names = [r["name"] for r in roles]
    deps = {r["name"]: [d for d in r.get("depends_on", []) if d in names] for r in roles}
    level: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(n: str) -> int:
        if n in level:
            return level[n]
        if n in visiting:
            raise ValueError(f"The workflow has a cycle through {n}")
        visiting.add(n)
        level[n] = 1 + max((depth(d) for d in deps[n]), default=-1)
        visiting.discard(n)
        return level[n]

    for n in names:
        depth(n)
    out: list[list[str]] = [[] for _ in range(max(level.values(), default=-1) + 1)]
    for n in names:
        out[level[n]].append(n)
    return out


def validate_spec(spec: dict) -> list[str]:
    """Return a list of problems with a custom architecture spec; empty if valid."""
    problems: list[str] = []
    role_list = spec.get("roles", [])
    roles = {r.get("name") for r in role_list}
    if not roles:
        return ["Architecture has no agents."]
    if len(role_list) > MAX_AGENTS:
        problems.append(f"At most {MAX_AGENTS} agents.")
    if len(roles) != len(role_list):
        problems.append("Agent names must be unique.")
    for r in role_list:
        n = r.get("name") or ""
        if not NAME_RE.match(n):
            problems.append(f"Agent name '{n}' must start with a letter and use only lowercase letters, digits and _.")
        if not (r.get("system") or "").strip():
            problems.append(f"{n} needs a prompt that describes its responsibility.")
        for d in r.get("depends_on", []):
            if d not in roles:
                problems.append(f"{n} depends on {d}, which doesn't exist.")
        if r.get("max_retries") is not None and not 0 <= int(r["max_retries"]) <= 5:
            problems.append(f"{n}: retry limit must be between 0 and 5.")
        if r.get("max_tokens") is not None and not 16 <= int(r["max_tokens"]) <= 8192:
            problems.append(f"{n}: max tokens must be between 16 and 8192.")
        if r.get("budget_usd") is not None and float(r["budget_usd"]) <= 0:
            problems.append(f"{n}: budget must be more than $0, or blank for no limit.")
        c = r.get("condition")
        if c and c.get("type", "always") != "always":
            if c.get("type") not in ("if_contains", "if_not_contains"):
                problems.append(f"{n}: unknown condition type {c.get('type')}.")
            elif c.get("role") not in r.get("depends_on", []):
                problems.append(f"{n}: its condition must check an agent it depends on.")
            elif not (c.get("text") or "").strip():
                problems.append(f"{n}: its condition needs text to look for.")
    staged: list[str] = [r for stage in spec.get("stages", []) for r in stage]
    if sorted(staged) != sorted(roles):
        problems.append("Every agent must appear in exactly one stage.")
    seen: set[str] = set()
    for stage in spec.get("stages", []):
        for name in stage:
            role = next((r for r in role_list if r.get("name") == name), None)
            if role is None:
                continue
            for dep in role.get("depends_on", []):
                if dep not in seen:
                    problems.append(f"{name} depends on {dep}, which has not run by that stage.")
        seen.update(stage)
    final = spec.get("final_role")
    if final not in roles:
        problems.append("final_role must name one of the agents.")
    else:
        used = {d for r in role_list for d in r.get("depends_on", [])}
        for r in role_list:
            if r.get("name") != final and r.get("name") not in used:
                problems.append(f"{r.get('name')}'s output isn't used by any agent, and it isn't the final agent.")
        if (next(r for r in role_list if r.get("name") == final).get("condition") or {}).get("type", "always") != "always":
            problems.append("The final agent can't be conditional: every run needs a final answer.")
    return problems
