"""Dynamic model routing.

A routed configuration sends each task to one of several configurations (architecture plus
model) based on the task's difficulty or category. Its spec looks like:

    {"router": {"by": "difficulty",
                "routes": {"beginner": ROUTE, "intermediate": ROUTE, ...},
                "default": ROUTE},
     "roles": [...], "stages": [...], "final_role": ...}   # the default route's roles, for display

    ROUTE = {"label", "agent_configuration_id", "provider_key", "model_id", "spec"}

Routes carry a snapshot of their configuration's spec, so editing a configuration later doesn't
change what a past routed experiment ran.
"""

from __future__ import annotations


def is_routed(spec: dict | None) -> bool:
    return bool(spec and spec.get("router"))


def resolve(spec: dict, provider_key: str, model_id: str, task) -> tuple[dict, str, str, str | None]:
    """(spec, provider_key, model_id, route label) to run `task` with."""
    if not is_routed(spec):
        return spec, provider_key, model_id, None
    r = spec["router"]
    key = getattr(task, r.get("by", "difficulty"), None) if not isinstance(task, dict) else task.get(r.get("by", "difficulty"))
    route = (r.get("routes") or {}).get(key) or r["default"]
    return route["spec"], route["provider_key"], route["model_id"], route.get("label") or key


def route_models(spec: dict) -> set[str]:
    if not is_routed(spec):
        return set()
    r = spec["router"]
    return {x["model_id"] for x in list((r.get("routes") or {}).values()) + [r["default"]]}


def participating_models(spec: dict | None, model_id: str | None) -> set[str]:
    """Every model that can write any part of an answer: the configuration's model, each role's own
    model override, and every route's models. Used to keep a judge from grading its own work."""
    spec = spec or {}
    out = {model_id} if model_id else set()
    for role in spec.get("roles", []):
        if role.get("model"):
            out.add(role["model"])
    if is_routed(spec):
        r = spec["router"]
        for route in list((r.get("routes") or {}).values()) + [r["default"]]:
            out |= participating_models(route.get("spec"), route.get("model_id"))
    return out


def build_routed_spec(by: str, routes: dict[str, dict], default: dict) -> dict:
    return {"router": {"by": by, "routes": routes, "default": default},
            "roles": default["spec"]["roles"], "stages": default["spec"]["stages"],
            "final_role": default["spec"]["final_role"]}
