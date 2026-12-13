"""In-process publish/subscribe for live execution events, plus a snapshot of
each experiment's current agent states so a client that connects mid-run can
draw the graph immediately."""

from __future__ import annotations

import asyncio
from collections import defaultdict

_subscribers: dict[int, set[asyncio.Queue]] = defaultdict(set)
_snapshots: dict[int, dict] = {}


def subscribe(experiment_id: int) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=1000)
    _subscribers[experiment_id].add(q)
    return q


def unsubscribe(experiment_id: int, q: asyncio.Queue) -> None:
    _subscribers[experiment_id].discard(q)


def snapshot(experiment_id: int) -> dict:
    return _snapshots.get(experiment_id, {"runs": {}})


def _apply(experiment_id: int, event: dict) -> None:
    snap = _snapshots.setdefault(experiment_id, {"runs": {}})
    run_id = event.get("run_id")
    if run_id is None:
        if event["type"] == "experiment_status":
            snap["status"] = event["status"]
        return
    run = snap["runs"].setdefault(str(run_id), {"agents": {}, "status": "running"})
    if event["type"] == "run_started":
        run.update({"arm": event.get("arm"), "task": event.get("task"), "status": "running"})
    elif event["type"] in ("agent_status", "agent_done"):
        run["agents"][event["agent"]] = {k: v for k, v in event.items() if k not in ("type", "run_id")}
    elif event["type"] == "run_finished":
        run["status"] = event.get("status")
        run["result"] = {k: event.get(k) for k in ("success", "failure_type", "latency_ms", "cost_usd")}
        # Keep only the most recent finished runs in the snapshot.
        finished = [k for k, v in snap["runs"].items() if v.get("status") != "running"]
        for k in finished[:-8]:
            snap["runs"].pop(k, None)


def publish(experiment_id: int, event: dict) -> None:
    _apply(experiment_id, event)
    for q in list(_subscribers.get(experiment_id, ())):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass
